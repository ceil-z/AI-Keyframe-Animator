"""Zero-dependency HY-Motion 1.0 Cloud Text-to-Motion Client & DeepSeek Story Director.

Connects Blender directly to Tencent HY-Motion 1.0 Gradio API (either the official
HuggingFace Cloud Space `https://tencent-hy-motion-1-0.hf.space` or any self-hosted
`gradio_app.py` server) using only Python standard library (`urllib.request`, `json`,
`threading`, `hashlib`, `re`, `html`).

Key architectural optimization:
- Instead of downloading the 16.8 MB textured wooden-mannequin FBX per clip (which stalls
  over international links), extracts the exact lossless 30fps 52-joint SMPL-H motion data
  embedded in `<script id="smpl-data-json">` directly from the Gradio completion payload
  (~150-450 KB — 38x smaller!) and caches it as compact `.hymotion.json` files inside the
  user's Motion Library so `motion_stitcher.py` can retarget and chain clips in <0.05s!
- Combines with DeepSeek V4.1 Flash (or any configured OpenAI-compatible LLM) to split a
  long Chinese or English cinematic story into multiple well-paced HY-Motion segments
  (each 1.5–10s), generate each clip in the background, and automatically hand them to
  the v2.0 C2 Seamless Motion Stitcher!
"""

from __future__ import annotations

import hashlib
import math
import html as html_lib
import http.client
import json
import os
import random
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .compat import check_online_access_allowed, is_local_url
from . import local_motion_backends as local
from . import modelscope_motion as ms
from . import free_motion as free
from .llm_client import (
    LLMClientError,
    LLMConfig,
    call_chat_completion,
    extract_json_from_text,
)
from .net_utils import http_request_bytes, http_stream_sse_lines, is_retryable_network_exc


T2M_PROVIDER_PRESETS: Dict[str, Dict[str, Any]] = {
    "HY_MOTION_HF_OFFICIAL": {
        "label": "腾讯官方 HY-Motion 1.0 云端 (HuggingFace Space)",
        "base_url": "https://tencent-hy-motion-1-0.hf.space",
        "env_var": "HF_TOKEN",
        "description": "腾讯混元官方云端 GPU 服务（免本机高配显卡；填免费 HF Token 可使用账号每日配额（仍有限制））",
    },
    "HY_MOTION_LOCAL_BRIDGE": {
        "label": "本地 HY-Motion 官方模型桥接（CUDA / CPU 实验）",
        "base_url": "http://127.0.0.1:7861",
        "env_var": "", "description": "连接随统一发行包提供的本机推理桥接，不发送 HF / DeepSeek Key",
    },
    "HY_MOTION_COMFYUI": {
        "label": "本地 ComfyUI HY-Motion（低内存 / Intel / AMD 实验）",
        "base_url": "http://127.0.0.1:8188",
        "env_var": "", "description": "通过 ComfyUI 工作流和 SMPL-H 输出节点生成可直接拼接的动作",
    },
    "HY_MOTION_MODELSCOPE": {
        "label": "魔搭创空间 HY-Motion（独立部署）",
        "base_url": "", "env_var": "",
        "description": "使用本人或已获授权的魔搭 Gradio 服务；需先部署模型，受魔搭资源限制",
    },
    "HY_MOTION_CUSTOM": {
        "label": "自定义 / 自建 HY-Motion 1.0 Gradio 服务",
        "base_url": "http://127.0.0.1:7860",
        "env_var": "HY_MOTION_TOKEN",
        "description": "连接任意自建服务器（AutoDL / RunPod / Colab / 本地 gradio_app.py）",
    },
}
for _key, _label in free.LABELS.items():
    T2M_PROVIDER_PRESETS[_key] = {"label": _label + "（完全本地）", "base_url": "", "env_var": "", "description": "无云端算力费用；MDM/DiP 需独立安装官方模型环境，程序化无需模型"}


def get_t2m_provider_enum_items():
    # The first two numerical values match 3.3.4 preferences.
    order=("HY_MOTION_HF_OFFICIAL","HY_MOTION_CUSTOM","HY_MOTION_LOCAL_BRIDGE","HY_MOTION_COMFYUI","HY_MOTION_MODELSCOPE","FREE_PROCEDURAL","FREE_MDM","FREE_DIP")
    return [(key,T2M_PROVIDER_PRESETS[key]["label"],T2M_PROVIDER_PRESETS[key]["description"],i)
            for i,key in enumerate(order)]


LOCK_ALLOWED_BACKENDS = free.FREE_BACKENDS | frozenset(local.LOCAL_BACKENDS)


class T2MClientError(Exception):
    """Motion generation or parsing failed."""


class T2MQuotaError(T2MClientError):
    """Explicit quota exhaustion; only this permits automatic cloud-to-local failover."""


def _quota_error(message):
    text=str(message).lower()
    return ("quota" in text and any(x in text for x in
            ("exceed","exhaust","insufficient","not enough","limit","remaining","zerogpu"))) or "配额已用完" in text or "配额不足" in text


def _quota_message():
    return ("Hugging Face ZeroGPU GPU 配额不足（同一账号的 Token 共用额度）。"
            "可等待配额重置、使用账号允许的付费额度，或切换已部署的魔搭 / 本地 HY-Motion / ComfyUI / 独立 GPU Gradio。"
            "开启已部署的魔搭或本地备用后端后，明确的配额错误可自动切换；不会更换 HF 账号或 Token。")


@dataclass
class T2MConfig:
    base_url: str = "https://tencent-hy-motion-1-0.hf.space"
    auth_token: str = ""
    cfg_scale: float = 5.0
    timeout: float = 240.0
    cache_dir: str = ""
    max_retries: int = 5
    backend: str = "HY_MOTION_HF_OFFICIAL"
    local_model: str = "HY-Motion-1.0-Lite"
    gguf_name: str = "Qwen3-8B-Q4_K_M.gguf"
    fallback_backend: str = "OFF"
    fallback_url: str = ""
    fallback_timeout: float = 3600.0
    fallback_auth_token: str = ""
    fallback_model: str = ""
    free_only: bool = False  # Preference default is True; existing API clients opt in.
    cpu_python: str = ""
    cpu_repo: str = ""
    cpu_mdm_model: str = ""
    cpu_dip_model: str = ""
    cpu_threads: int = 4
    cpu_trusted: bool = False
    proxy_url: str = ""  # Blank=auto (system proxy + direct + Schannel fallback), or "DIRECT" / "http://127.0.0.1:7892"


@dataclass
class MotionSegmentPlan:
    title: str
    prompt_en: str
    duration_sec: float = 4.0
    speed: float = 1.0
    blend_frames: int = 18
    blend_mode: str = "CROSSFADE"  # "CROSSFADE" | "BRIDGE"
    align_position: bool = True
    align_yaw: bool = True
    seed: int = 42


@dataclass
class T2MGeneratedClip:
    filepath: str
    title: str
    prompt_en: str
    duration_sec: float
    frame_count: int
    fps: float = 30.0
    seed: int = 42
    elapsed_sec: float = 0.0
    from_cache: bool = False
    speed: float = 1.0
    blend_frames: int = 18
    blend_mode: str = "CROSSFADE"
    align_position: bool = True
    align_yaw: bool = True
    backend: str = ""


@dataclass
class T2MJobResult:
    summary: str
    clips: List[T2MGeneratedClip] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    elapsed_sec: float = 0.0
    cache_dir: str = ""


def resolve_t2m_token(configured_token: str, provider_id: str) -> str:
    if provider_id in local.LOCAL_BACKENDS or provider_id in free.FREE_BACKENDS:
        return ""
    if provider_id==ms.BACKEND:
        return (configured_token or "").strip()
    tok = (configured_token or "").strip()
    if tok:
        return tok
    preset = T2M_PROVIDER_PRESETS.get(provider_id, {})
    env_var = preset.get("env_var", "")
    if env_var and os.environ.get(env_var):
        return os.environ[env_var].strip()
    fallbacks=("HF_TOKEN","HUGGINGFACE_HUB_TOKEN") if provider_id=="HY_MOTION_HF_OFFICIAL" else ("HY_MOTION_TOKEN",)
    for fallback in fallbacks:
        if os.environ.get(fallback):
            return os.environ[fallback].strip()
    return ""


def normalize_gradio_base_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        raise T2MClientError("HY-Motion 服务地址不能为空，请在偏好设置或面板中填写。")
    if not (url.startswith("http://") or url.startswith("https://")):
        url = "https://" + url
    # Strip accidental /gradio_api suffix
    if url.endswith("/gradio_api"):
        url = url[: -len("/gradio_api")]
    return url


def _build_gradio_headers(auth_token: str = "", accept: Optional[str] = None, content_type: Optional[str] = None) -> Dict[str, str]:
    headers = {
        "User-Agent": "Blender-AI-Keyframe-Animator/2.1",
        "Connection": "close",
    }
    if content_type:
        headers["Content-Type"] = content_type
    if accept:
        headers["Accept"] = accept
    tok = (auth_token or "").strip()
    if tok:
        headers["Authorization"] = tok if tok.lower().startswith("bearer ") else f"Bearer {tok}"
    return headers


def _is_retryable_network_exc(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in {408, 429, 500, 502, 503, 504}
    return isinstance(
        exc,
        (
            ssl.SSLError,
            http.client.HTTPException,
            ConnectionError,
            TimeoutError,
            socket.timeout,
            urllib.error.URLError,
            OSError,
        ),
    )


def _format_gradio_error(raw_msg: str, base_url: str) -> str:
    msg = (raw_msg or "").strip()
    low = msg.lower()
    if _quota_error(msg):
        return _quota_message()
    if "sleeping" in low or "building" in low or "paused" in low:
        return f"云端 HY-Motion 服务正在休眠唤醒或重启中（{base_url}），请稍等 30 秒后重试。"
    # Try parsing JSON error payload from Gradio SSE
    try:
        j = json.loads(msg)
        if isinstance(j, dict):
            err_txt = j.get("error") or j.get("message") or j.get("title") or msg
            if _quota_error(err_txt):
                return _quota_message()
            return f"HY-Motion 云端返回错误：{err_txt}"
    except Exception:
        pass
    return f"HY-Motion 生成失败：{msg[:400]}"


def extract_smpl_frames_from_gradio_html(html_str: str) -> List[Dict[str, Any]]:
    """Extract lossless 30fps SMPL-H frames (`Rh`, `Th`, `poses`) from HY-Motion Gradio HTML output.

    Supports both the outer `<iframe srcdoc="...">` wrapper returned by `/generate_motion_func`
    and raw unescaped `index_wooden_static.html` content.
    """
    if not isinstance(html_str, str) or not html_str.strip():
        raise T2MClientError("HY-Motion 返回了空的 HTML 预览内容。")

    if "Motion generation failed" in html_str or html_str.lstrip().startswith("❌"):
        if _quota_error(html_str):
            raise T2MQuotaError(_quota_message())
        raise T2MClientError(f"HY-Motion 云端推理报错：{html_str.strip()[:300]}")

    inner = html_str
    m_src = re.search(r'srcdoc="([^"]+)"', html_str, re.DOTALL)
    if m_src:
        inner = html_lib.unescape(m_src.group(1))
    elif "smpl-data-json" not in html_str and "&quot;" in html_str:
        inner = html_lib.unescape(html_str)

    m_json = re.search(
        r'<script[^>]*id=["\']smpl-data-json["\'][^>]*>(.*?)</script>',
        inner,
        re.DOTALL | re.IGNORECASE,
    )
    if not m_json:
        raise T2MClientError(
            "未能从 HY-Motion 返回结果中解析到 `smpl-data-json` 骨骼数据（服务端模板格式可能已变更）。"
        )

    try:
        raw_frames = json.loads(m_json.group(1).strip())
    except json.JSONDecodeError as exc:
        raise T2MClientError(f"解析 HY-Motion 骨骼 JSON 失败：{exc}") from exc

    if not isinstance(raw_frames, list) or len(raw_frames) < 2:
        raise T2MClientError("HY-Motion 返回的动作帧数过少（不足 2 帧）。")

    compact_frames: List[Dict[str, Any]] = []
    for fr_idx, frame_entry in enumerate(raw_frames):
        # Format from visualize_mesh_web.py: frame_entry is [ { "id": 0, "Rh": [[3]], "Th": [[3]], "poses": [[156]] } ]
        person = frame_entry[0] if isinstance(frame_entry, list) and frame_entry else frame_entry
        if not isinstance(person, dict):
            continue

        rh = person.get("Rh")
        th = person.get("Th")
        poses = person.get("poses")

        # Unwrap nested [[...]] -> [...]
        if isinstance(rh, list) and rh and isinstance(rh[0], list):
            rh = rh[0]
        if isinstance(th, list) and th and isinstance(th[0], list):
            th = th[0]
        if isinstance(poses, list) and poses and isinstance(poses[0], list):
            poses = poses[0]

        if not (isinstance(rh, list) and len(rh) == 3 and isinstance(th, list) and len(th) == 3 and isinstance(poses, list) and len(poses) >= 66):
            raise T2MClientError(f"第 {fr_idx} 帧 SMPL-H 数据结构异常。")

        compact_frames.append(
            {
                "Rh": [float(v) for v in rh],
                "Th": [float(v) for v in th],
                "poses": [float(v) for v in poses],
            }
        )

    if len(compact_frames) < 2:
        raise T2MClientError("解析后的有效 SMPL-H 动作帧不足 2 帧。")

    return compact_frames


def _slugify_filename(text: str, max_len: int = 36) -> str:
    s = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]+", "_", (text or "").strip()).strip("_")
    if not s:
        s = "motion"
    return s[:max_len]


def _default_cache_dir(configured_dir: str = "") -> Path:
    if configured_dir and configured_dir.strip():
        p = Path(configured_dir.strip())
    else:
        p = Path.home() / "Documents" / "AI_Motion_Library"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _verify_hf_token(auth_token: str, proxy_url: str = "") -> Tuple[Optional[bool], str]:
    """Verify a HuggingFace `hf_...` token via `/api/whoami-v2`. Returns `(ok_or_none, detail)`."""
    tok = (auth_token or "").strip()
    if not tok:
        return None, ""
    headers = _build_gradio_headers(tok, accept="application/json")
    try:
        raw, _route = http_request_bytes(
            url="https://huggingface.co/api/whoami-v2",
            method="GET",
            headers=headers,
            timeout=15.0,
            proxy_url=proxy_url,
            max_retries=3,
        )
        info = json.loads(raw.decode("utf-8", errors="replace"))
        uname = info.get("name") or info.get("fullname") or "已认证用户"
        is_pro = bool(info.get("isPro"))
        tier = "Pro" if is_pro else "Free"
        return True, f"HF 账号已验证: {uname} ({tier})"
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            return False, f"HF Token 无效或权限不足 (HTTP {exc.code})，请重新复制正确的 Read Token"
        return None, f"HF Token 校验跳过 (HTTP {exc.code})"
    except Exception:
        return None, "HF Token 已填入（whoami 校验超时跳过）"


def _backend_url(config):
    if config.free_only and config.backend not in LOCK_ALLOWED_BACKENDS:
        raise T2MClientError("零云端费用锁定：请选择本地 CPU、HY-Motion 官方桥接或本机 ComfyUI；远程服务需明确解锁。")
    if config.backend in free.FREE_BACKENDS:
        return "local-cpu"
    if config.backend in local.LOCAL_BACKENDS:
        return local.local_url(config.base_url)
    if config.backend==ms.BACKEND:
        return ms.studio_url(config.base_url)
    if config.backend=="HY_MOTION_HF_OFFICIAL":
        return T2M_PROVIDER_PRESETS["HY_MOTION_HF_OFFICIAL"]["base_url"]
    return normalize_gradio_base_url(config.base_url)


def test_t2m_connection(config: T2MConfig) -> Tuple[bool, str]:
    """Verify HY-Motion 1.0 Gradio server is reachable and exposes `/generate_motion_func`."""
    try:
        base_url = _backend_url(config)
        if config.backend in free.FREE_BACKENDS:
            return True, free.status(config)
    except Exception as exc:
        return False, str(exc)
    allowed, reason = check_online_access_allowed(base_url)
    if not allowed:
        return False, reason

    if config.backend in local.LOCAL_BACKENDS:
        try:return True,local.status(config)
        except Exception as e:return False,"本地后端检查失败："+str(e)
    if config.backend==ms.BACKEND:
        try:return True,ms.status(config)
        except Exception as e:return False,"魔搭后端检查失败："+str(e)
    info_url = f"{base_url}/gradio_api/info"
    headers = _build_gradio_headers(config.auth_token, accept="application/json")

    try:
        raw_bytes, route_lbl = http_request_bytes(
            url=info_url,
            method="GET",
            headers=headers,
            timeout=20.0,
            proxy_url=config.proxy_url,
            max_retries=max(4, int(config.max_retries)),
        )
        data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except Exception as exc:
        return (
            False,
            f"无法连接 HY-Motion 服务（{base_url}）：{exc}\n"
            "排查建议：若使用了代理工具（Clash/v2ray等），可在下方“代理地址”填 `http://127.0.0.1:端口` 或填 `DIRECT` 切换直连，或切换代理节点后重试。",
        )

    endpoints = data.get("named_endpoints") or {}
    if "/generate_motion_func" not in endpoints:
        return False, f"服务已响应，但未找到 `/generate_motion_func` 接口（可用端点: {list(endpoints.keys())[:5]}）"

    auth_note = "未填 Token（使用匿名配额）"
    if config.auth_token.strip():
        if "hf.space" in base_url.lower() and config.auth_token.strip().startswith("hf_"):
            tok_ok, tok_msg = _verify_hf_token(config.auth_token, proxy_url=config.proxy_url)
            if tok_ok is False:
                return False, f"HY-Motion 服务可连通（通道: {route_lbl}），但 {tok_msg}"
            auth_note = tok_msg or "已配置 HF Token"
        else:
            auth_note = "已配置 Token"

    return True, f"连接成功！通道: {route_lbl} ｜ {auth_note}"


def _generate_one_backend(
    config: T2MConfig,
    prompt_en: str,
    duration_sec: float = 4.0,
    seed: Optional[int] = None,
    title: str = "",
    cancel_event: Optional[threading.Event] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> T2MGeneratedClip:
    """Call HY-Motion 1.0 Gradio API to generate one 30fps SMPL-H motion clip and save as `.hymotion.json`."""
    try:
        base_url = _backend_url(config)
    except Exception as exc:
        raise T2MClientError(str(exc)) from exc
    prompt_clean = (prompt_en or "").strip()
    if not prompt_clean:
        raise T2MClientError("动作提示词不能为空。")

    dur = max(0.5, min(12.0, round(float(duration_sec), 2)))
    cfg_val = max(1.0, min(10.0, round(float(config.cfg_scale), 2)))
    seed_int = int(seed) if seed is not None else random.randint(1, 99999)
    seed_str = str(seed_int)

    cache_root = _default_cache_dir(config.cache_dir)
    if config.backend in free.FREE_BACKENDS:
        return _generate_free(config, prompt_clean, dur, seed_int, cfg_val, title, cache_root, cancel_event, progress_callback)
    identity="hymotion_v1" if config.backend=="HY_MOTION_HF_OFFICIAL" else f"hymotion_v2|{config.backend}|{base_url}|{config.local_model}|{config.gguf_name}"
    cache_key = hashlib.sha1(
        f"{identity}|{prompt_clean.lower()}|{dur:.2f}|{seed_int}|{cfg_val:.2f}".encode("utf-8")
    ).hexdigest()[:10]
    slug = _slugify_filename(title or prompt_clean)
    out_path = cache_root / f"hm_{slug}_{cache_key}.hymotion.json"

    # Fast local disk cache hit!
    candidates = [out_path] + [f for f in cache_root.glob(f"hm_*_{cache_key}.hymotion.json") if f != out_path]
    for cached_path in candidates:
        if not cached_path.is_file() or cached_path.stat().st_size <= 200:
            continue
        try:
            cached = json.loads(cached_path.read_text(encoding="utf-8"))
            frames = cached.get("frames") or []
            if (cached.get("format")=="hymotion_smplh_v1" and
                float(cached.get("fps",0))==30.0 and
                str(cached.get("prompt","")).strip().lower()==prompt_clean.lower() and
                float(cached.get("duration",-1))==dur and int(cached.get("seed",-1))==seed_int and
                float(cached.get("cfg_scale",-1))==cfg_val and
                _valid_cached_frames(frames)):

                if progress_callback:
                    progress_callback(f"命中本地动作库缓存：{cached_path.name}")
                return T2MGeneratedClip(
                    filepath=str(cached_path.resolve()),
                    title=title or cached.get("title") or slug,
                    prompt_en=prompt_clean,
                    duration_sec=dur,
                    frame_count=len(frames),
                    fps=float(cached.get("fps", 30.0)),
                    seed=seed_int,
                    elapsed_sec=0.0,
                    from_cache=True,
                    backend=config.backend,
                )
        except Exception:
            pass

    if cancel_event and cancel_event.is_set():
        raise T2MClientError("用户已取消生成。")
    allowed, reason = check_online_access_allowed(base_url)
    if not allowed:
        raise T2MClientError(reason)
    t0 = time.time()
    if config.backend in local.LOCAL_BACKENDS:
        try:
            frames=local.generate(config,prompt_clean,dur,seed_int,cfg_val,cancel_event,progress_callback)
        except Exception as exc:
            raise T2MClientError("本地 HY-Motion 生成失败："+str(exc)) from exc
    elif config.backend==ms.BACKEND:
        try:
            frames=ms.generate(config,prompt_clean,dur,seed_int,cfg_val,cancel_event,progress_callback)
        except Exception as exc:
            raise T2MClientError("魔搭 HY-Motion 生成失败："+str(exc)) from exc
    else:
        post_url = f"{base_url}/gradio_api/call/generate_motion_func"
        payload = {
            "data": [
                prompt_clean,
                prompt_clean,
                seed_str,
                dur,
                cfg_val,
            ]
        }
        post_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        post_headers = _build_gradio_headers(config.auth_token, accept="application/json", content_type="application/json")
        max_retries = max(1, int(config.max_retries))

        if progress_callback:
            progress_callback("正在提交任务到 HY-Motion 1.0 云端 GPU...")

        try:
            resp_bytes, _route = http_request_bytes(
                url=post_url,
                method="POST",
                data=post_bytes,
                headers=post_headers,
                timeout=min(45.0, float(config.timeout)),
                proxy_url=config.proxy_url,
                cancel_event=cancel_event,
                max_retries=max_retries,
                progress_callback=progress_callback,
            )
            body = json.loads(resp_bytes.decode("utf-8", errors="replace"))
            event_id = body.get("event_id")
            if not event_id:
                raise T2MClientError(f"HY-Motion 未返回有效 event_id：{body}")
        except T2MClientError:
            raise
        except Exception as exc:
            if cancel_event and cancel_event.is_set():
                raise T2MClientError("用户已取消生成。") from exc
            if _quota_error(exc):
                raise T2MQuotaError(_quota_message()) from exc
            raise T2MClientError(f"提交 HY-Motion 请求失败：{exc}") from exc

        # Phase 2: Stream SSE completion payload with automatic proxy/TLS1.2/Schannel fallback!
        sse_url = f"{base_url}/gradio_api/call/generate_motion_func/{event_id}"
        sse_headers = _build_gradio_headers(config.auth_token, accept="text/event-stream")
        final_data: Optional[List[Any]] = None

        if progress_callback:
            progress_callback("云端 GPU 排队与 3D 动捕推理中（约 20~60 秒）...")

        try:
            cur_event: Optional[str] = None
            for line in http_stream_sse_lines(
                url=sse_url,
                headers=sse_headers,
                timeout=max(90.0, float(config.timeout)),
                proxy_url=config.proxy_url,
                cancel_event=cancel_event,
                max_retries=max_retries,
                progress_callback=progress_callback,
            ):
                if cancel_event and cancel_event.is_set():
                    raise T2MClientError("用户已取消生成。")
                if not line:
                    continue
                if line.startswith("event:"):
                    cur_event = line.split(":", 1)[1].strip()
                    if cur_event == "heartbeat" and progress_callback:
                        progress_callback("云端 GPU 正在生成 3D 骨骼动作...")
                    elif cur_event == "complete" and progress_callback:
                        progress_callback("推理完成，正在接收 30fps SMPL-H 骨骼数据...")
                elif line.startswith("data:"):
                    data_str = line.split(":", 1)[1].strip()
                    if cur_event == "complete":
                        final_data = json.loads(data_str)
                        break
                    elif cur_event == "error":
                        if _quota_error(data_str):
                            raise T2MQuotaError(_quota_message())
                        raise T2MClientError(_format_gradio_error(data_str, base_url))
        except T2MClientError:
            raise
        except Exception as exc:
            if cancel_event and cancel_event.is_set():
                raise T2MClientError("用户已取消生成。") from exc
            if _quota_error(exc):
                raise T2MQuotaError(_quota_message()) from exc
            raise T2MClientError(f"等待 HY-Motion 云端结果失败：{exc}") from exc

        if not isinstance(final_data, list) or not final_data:
            raise T2MClientError("HY-Motion 返回的数据格式无效。")

        html_out = final_data[0]
        frames = extract_smpl_frames_from_gradio_html(html_out)

    if cancel_event and cancel_event.is_set():
        raise T2MClientError("用户已取消生成。")
    if not _valid_cached_frames(frames):
        raise T2MClientError("后端返回无效或非有限数值的动作帧。")
    # Save compact `.hymotion.json` atomically into local Motion Library!
    file_doc = {
        "format": "hymotion_smplh_v1",
        "fps": 30.0,
        "title": title or slug,
        "prompt": prompt_clean,
        "duration": dur,
        "seed": seed_int,
        "cfg_scale": cfg_val,
        "backend": config.backend,
        "frames": frames,
    }
    tmp_path = out_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(file_doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    tmp_path.replace(out_path)

    elapsed = round(time.time() - t0, 2)
    return T2MGeneratedClip(
        filepath=str(out_path.resolve()),
        title=title or slug,
        prompt_en=prompt_clean,
        duration_sec=dur,
        frame_count=len(frames),
        fps=30.0,
        seed=seed_int,
        elapsed_sec=elapsed,
        from_cache=False,
        backend=config.backend,
    )


def _generate_free(config, prompt, dur, seed, cfg, title, root, cancel, progress):
    if cancel and cancel.is_set():raise T2MClientError("用户已取消。")
    try:
        identity = free.identity(config)
        cache_id=hashlib.sha256(f"free-v1|{identity}|{prompt}|{dur}|{seed}|{cfg}".encode()).hexdigest()[:16]
        slug=_slugify_filename(title or prompt)
        path=root/f"{config.backend.lower()}_{slug}_{cache_id}.hymotion.json"
        started=time.monotonic(); frames=None; hit=False
        if path.is_file():
            try:
                doc=json.loads(path.read_text(encoding="utf-8"))
                if doc.get("backend")==config.backend and doc.get("cache_id")==cache_id and doc.get("fps")==30 and _valid_cached_frames(doc.get("frames")):
                    frames=doc["frames"];hit=True
                    if progress:progress("命中本地 CPU 动作缓存")
            except (OSError,ValueError,TypeError):pass
        if frames is None:
            frames=free.generate(replace(config,cfg_scale=cfg),prompt,dur,seed,cancel,progress)
            if cancel and cancel.is_set():raise T2MClientError("用户已取消。")
            if not _valid_cached_frames(frames):raise ValueError("本地后端返回无效动作帧")
            doc={"format":"hymotion_smplh_v1","fps":30,"title":title or slug,"prompt":prompt,"duration":len(frames)/30,"seed":seed,"cfg_scale":cfg,"backend":config.backend,"cache_id":cache_id,"source_kind":"procedural" if config.backend=="FREE_PROCEDURAL" else "humanml3d_xyz_reconstructed","frames":frames}
            import tempfile
            fd,tmp=tempfile.mkstemp(prefix=".cpu-motion-",suffix=".tmp",dir=str(root))
            try:
                with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(doc,f,ensure_ascii=False,separators=(",",":"),allow_nan=False)
                os.replace(tmp,path)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
        return T2MGeneratedClip(str(path.resolve()),title or slug,prompt,len(frames)/30,len(frames),fps=30.0,seed=seed,elapsed_sec=round(time.monotonic()-started,2),from_cache=hit,backend=config.backend)
    except T2MClientError:raise
    except Exception as exc:raise T2MClientError(f"{free.LABELS[config.backend]} 失败（未切换云端）：{exc}") from exc


def _valid_cached_frames(frames):
    if not isinstance(frames,list) or not 2<=len(frames)<=3600:
        return False
    for row in frames:
        if not isinstance(row,dict):
            return False
        for k,lengths in (("Rh",{3}),("Th",{3}),("poses",{66,69,156})):
            values=row.get(k)
            if not isinstance(values,list) or len(values) not in lengths:
                return False
            if any(type(v) not in (int,float) or not math.isfinite(v) for v in values):
                return False
    return True


def fallback_config(config):
    if config.free_only or config.backend!="HY_MOTION_HF_OFFICIAL":
        return None
    if config.fallback_backend==ms.BACKEND:
        return replace(config,backend=ms.BACKEND,base_url=ms.studio_url(config.fallback_url),
                       auth_token=config.fallback_auth_token,local_model=config.fallback_model or config.local_model,
                       timeout=config.fallback_timeout,fallback_backend="OFF",fallback_url="",
                       fallback_auth_token="",fallback_model="")
    if config.fallback_backend not in local.LOCAL_BACKENDS:
        return None
    base=config.fallback_url or T2M_PROVIDER_PRESETS[config.fallback_backend]["base_url"]
    return replace(config,backend=config.fallback_backend,base_url=local.local_url(base),
                   auth_token="",proxy_url="DIRECT",timeout=config.fallback_timeout,
                   fallback_backend="OFF",fallback_url="",fallback_auth_token="",fallback_model="")


class MotionBackendSession:
    """One film generation uses a single primary and an explicitly selected authorized backup.
    Never switches to another account, sends credentials to a local backend, or
    retries uncertain remote inference on another service.
    """
    def __init__(self,config):
        self.config=config
        self.switched=False

    def generate(self,**kwargs):
        if kwargs.get("seed") is None:
            kwargs["seed"]=random.randint(1,99999)
        try:
            return _generate_one_backend(self.config,**kwargs)
        except T2MQuotaError as exc:
            try:
                backup=fallback_config(self.config)
            except Exception as config_exc:
                raise T2MClientError(f"{exc} 备用后端配置无效：{config_exc}") from config_exc
            cancel=kwargs.get("cancel_event")
            if backup is None or (cancel and cancel.is_set()):
                raise
            progress=kwargs.get("progress_callback")
            if progress:
                progress("云端配额不足，正在切换已授权的备用后端（不发送 HF Token）")
            self.config=backup
            self.switched=True
            try:
                return _generate_one_backend(self.config,**kwargs)
            except Exception as local_exc:
                raise T2MClientError(f"{exc} 备用后端未完成：{local_exc}") from local_exc


def generate_hymotion_clip(config,prompt_en,duration_sec=4.0,seed=None,title="",
                           cancel_event=None,progress_callback=None):
    return MotionBackendSession(config).generate(
        prompt_en=prompt_en,duration_sec=duration_sec,seed=seed,title=title,
        cancel_event=cancel_event,progress_callback=progress_callback)


def _contains_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def plan_director_story_segments(
    llm_config: Optional[LLMConfig],
    story_prompt: str,
    single_clip_mode: bool = False,
    default_duration_sec: float = 4.5,
    max_segments: int = 6,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[str, List[MotionSegmentPlan]]:
    """Use DeepSeek / configured LLM to split a Chinese/English story into HY-Motion 1.0 segments.

    Falls back gracefully without LLM if `single_clip_mode=True` and the prompt is already English
    (or if LLM config has no API key for a remote provider).
    """
    story = (story_prompt or "").strip()
    if not story:
        raise T2MClientError("请先输入动作描述或电影剧情。")

    has_llm = bool(
        llm_config
        and llm_config.base_url.strip()
        and (llm_config.api_key.strip() or is_local_url(llm_config.base_url))
    )

    if not has_llm:
        if _contains_cjk(story):
            raise T2MClientError(
                "检测到中文剧情/动作描述，需要先配置 DeepSeek API Key 才能自动翻译与拆段；"
                "或者直接输入英文单段动作描述（如 `A person performs a backflip.`）即可免 Key 直出！"
            )
        dur = max(0.5, min(12.0, float(default_duration_sec)))
        return (
            f"直接文生真动捕：{story[:40]}",
            [
                MotionSegmentPlan(
                    title=_slugify_filename(story, 18),
                    prompt_en=story,
                    duration_sec=dur,
                    seed=random.randint(1, 99999),
                )
            ],
        )

    if single_clip_mode:
        sys_prompt = (
            "You are an expert Prompt Engineer for Tencent HY-Motion 1.0 (a 3D SMPL-H text-to-motion diffusion model).\n"
            "Convert the user's Chinese or English action request into ONE crystal-clear English physical motion prompt.\n"
            "HY-Motion 1.0 RULES:\n"
            "1. Always start with 'A person ...' and describe concrete full-body 3D kinematics (limbs, torso, footwork, rhythm).\n"
            "2. Avoid camera words, lighting, facial expressions, clothing, or multi-person interactions.\n"
            "3. Recommend an ideal duration_sec between 1.5 and 10.0 seconds (e.g. quick punch=2.5s, dance/flare=4.5~6.0s).\n"
            "Return ONLY strict JSON:\n"
            '{"summary":"简短中文动作说明","segments":[{"title":"中文短标题(2-8字)","prompt_en":"A person ...","duration_sec":4.5,"speed":1.0,"blend_frames":18,"blend_mode":"CROSSFADE","align_position":true,"align_yaw":true}]}'
        )
        user_msg = (
            f"USER ACTION REQUEST:\n{story}\n"
            f"PREFERRED DURATION HINT: {default_duration_sec:.1f}s (adjust naturally if needed, 1.5..10.0s).\n"
            "Return ONLY 1 segment in valid JSON."
        )
    else:
        sys_prompt = (
            "You are a 3D Film Motion Capture Director for Tencent HY-Motion 1.0 + Seamless Root-Motion Stitcher.\n"
            "Break the user's cinematic story into an ordered sequence of 1 to "
            f"{max(1, int(max_segments))} consecutive physical motion capture clips that will be seamlessly stitched together.\n"
            "HY-Motion 1.0 PROMPT RULES:\n"
            "1. Every `prompt_en` MUST start with 'A person ...' and describe ONE clear, physically grounded solo human action in 1-2 sentences.\n"
            "2. Design natural posture continuity across adjacent clips (e.g., if clip 1 ends crouching, clip 2 starts rising up from a crouch).\n"
            "3. Avoid camera angles, lighting, facial emotions, props that don't exist, or a second person.\n"
            "4. Keep each clip `duration_sec` between 2.0 and 9.0 seconds (sweet spot for HY-Motion 1.0 accuracy).\n"
            "5. Choose `blend_mode`: 'CROSSFADE' (14-24 frames) for fluid continuous motion (walk->dance->kick), "
            "or 'BRIDGE' (18-28 frames) when posture changes dramatically (e.g. floor spin -> standing pose).\n"
            "Return ONLY strict JSON:\n"
            '{"summary":"简短中文全片分镜摘要","segments":['
            '{"title":"街舞热身","prompt_en":"A person performs an energetic hip-hop street dance, stepping side to side and swinging both arms rhythmically.","duration_sec":4.5,"speed":1.0,"blend_frames":18,"blend_mode":"CROSSFADE","align_position":true,"align_yaw":true}'
            "]}"
        )
        user_msg = (
            f"USER CINEMATIC STORY:\n{story}\n"
            f"MAX SEGMENTS: {max_segments}\n"
            "Return ONLY valid JSON."
        )

    try:
        content, _, _, _ = call_chat_completion(
            config=llm_config,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_msg},
            ],
            cancel_event=cancel_event,
            override_reasoning_effort="none",
        )
        parsed = extract_json_from_text(content)
    except LLMClientError as exc:
        raise T2MClientError(f"AI 导演拆段/翻译失败：{exc}") from exc

    raw_segs = parsed.get("segments")
    if not isinstance(raw_segs, list) or not raw_segs:
        raise T2MClientError("AI 导演未返回有效的 segments 分镜列表。")

    segments: List[MotionSegmentPlan] = []
    limit = 1 if single_clip_mode else max(1, int(max_segments))
    for idx, seg in enumerate(raw_segs[:limit]):
        if not isinstance(seg, dict):
            continue
        p_en = str(seg.get("prompt_en") or seg.get("prompt") or "").strip()
        if not p_en:
            continue
        title = str(seg.get("title") or f"动作段{idx + 1}").strip()
        dur = max(1.0, min(11.0, float(seg.get("duration_sec", default_duration_sec))))
        spd = max(0.3, min(3.0, float(seg.get("speed", 1.0))))
        bf = max(0, min(60, int(seg.get("blend_frames", 18))))
        bm = str(seg.get("blend_mode", "CROSSFADE")).upper()
        if bm not in {"CROSSFADE", "BRIDGE"}:
            bm = "CROSSFADE"
        segments.append(
            MotionSegmentPlan(
                title=title,
                prompt_en=p_en,
                duration_sec=dur,
                speed=spd,
                blend_frames=bf,
                blend_mode=bm,
                align_position=bool(seg.get("align_position", True)),
                align_yaw=bool(seg.get("align_yaw", True)),
                seed=random.randint(1, 99999),
            )
        )

    if not segments:
        raise T2MClientError("AI 导演拆段结果中没有有效的英文动作描述。")

    summary = str(parsed.get("summary") or f"已拆分为 {len(segments)} 段真动捕动作").strip()
    return summary, segments


def direct_english_segments(story,single_clip_mode,default_duration_sec,max_segments):
    story=story.strip()
    if not story or _contains_cjk(story):
        raise T2MClientError("免导演模式需要英文动作提示词。长动作请每行输入一个英文片段。")
    lines=[story] if single_clip_mode else [line.strip() for line in story.splitlines() if line.strip()]
    if len(lines)>max(1,int(max_segments)):
        raise T2MClientError("英文片段数超过当前最大拆段数，请增大设置或分批生成。")
    return ("直接英文动作（未调用导演 API）",[
        MotionSegmentPlan(title=_slugify_filename(line,36),prompt_en=line,
            duration_sec=max(.5,min(12.,float(default_duration_sec))),
            seed=random.randint(1,99999),blend_frames=10,blend_mode="SMART")
        for line in lines])


class AsyncT2MTask:
    """Background worker executing DeepSeek story planning + multi-segment HY-Motion 1.0 generation."""

    def __init__(
        self,
        t2m_config: T2MConfig,
        llm_config: Optional[LLMConfig],
        story_prompt: str,
        single_clip_mode: bool = False,
        default_duration_sec: float = 4.5,
        max_segments: int = 5,
        explicit_seed: int = 0,
        metadata: Optional[Dict[str, Any]] = None,
        direct_english: bool = False,
    ) -> None:
        self.t2m_config = t2m_config
        self.llm_config = llm_config
        self.story_prompt = story_prompt
        self.single_clip_mode = single_clip_mode
        self.default_duration_sec = default_duration_sec
        self.max_segments = max_segments
        self.explicit_seed = int(explicit_seed)
        self.metadata = metadata or {}
        self.direct_english=bool(direct_english) or t2m_config.free_only or t2m_config.backend in free.FREE_BACKENDS
        if t2m_config.backend in free.FREE_BACKENDS or t2m_config.free_only:
            self.llm_config=None

        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self.done: bool = False
        self.result: Optional[T2MJobResult] = None
        self.error: Optional[str] = None
        self.progress_message: str = "正在启动所选文字动作后端..."
        self.started_at: float = time.time()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self.cancel_event.set()

    @property
    def elapsed(self) -> float:
        return round(time.time() - self.started_at, 1)

    def _set_progress(self, msg: str) -> None:
        with self._lock:
            self.progress_message = msg

    def snapshot(self) -> Tuple[bool, Optional[T2MJobResult], Optional[str], str]:
        with self._lock:
            return self.done, self.result, self.error, self.progress_message

    def _run(self) -> None:
        t0 = time.time()
        try:
            self._set_progress("阶段 1/2：准备动作片段..." if self.direct_english else "阶段 1/2：AI 导演正在拆分长动作并优化动捕提示词...")
            if self.t2m_config.free_only:
                _backend_url(self.t2m_config)  # Validate backend and loopback before any planning.
            if self.t2m_config.backend=="FREE_PROCEDURAL":
                parts=free.segments(self.story_prompt,self.single_clip_mode,self.max_segments)
                summary="本地关键词动作分段（程序化；无导演 API）"
                seg_plans=[MotionSegmentPlan(title=label,prompt_en=line,duration_sec=self.default_duration_sec,seed=random.randint(1,99999),blend_frames=10,blend_mode="SMART") for line,label in parts]
            elif self.direct_english:
                summary, seg_plans = direct_english_segments(
                    (self.story_prompt.replace(";","\n").replace("；","\n") if self.t2m_config.backend in free.MODEL_BACKENDS and not self.single_clip_mode else self.story_prompt),self.single_clip_mode,self.default_duration_sec,self.max_segments)
            else:
                summary, seg_plans = plan_director_story_segments(
                    llm_config=self.llm_config,
                    story_prompt=self.story_prompt,
                    single_clip_mode=self.single_clip_mode,
                    default_duration_sec=self.default_duration_sec,
                    max_segments=self.max_segments,
                    cancel_event=self.cancel_event,
                )

            if self.cancel_event.is_set():
                return

            generated: List[T2MGeneratedClip] = []
            warnings: List[str] = []
            if self.t2m_config.backend in free.MODEL_BACKENDS:warnings.append("22关节位置重建旋转；手指、轴向扭转为近似，不等同原生 SMPL-H 动捕")
            if self.t2m_config.backend=="FREE_PROCEDURAL":warnings.append("程序化基础动作，不是神经网络生成或真实动捕")
            total_n = len(seg_plans)
            session=MotionBackendSession(self.t2m_config)
            cache_dir = str(_default_cache_dir(self.t2m_config.cache_dir).resolve())

            for idx, sp in enumerate(seg_plans):
                if self.cancel_event.is_set():
                    return
                seg_seed = (self.explicit_seed + idx) if self.explicit_seed > 0 else sp.seed
                prefix = f"阶段 2/2：第 {idx + 1}/{total_n} 段 [{sp.title}] ({sp.duration_sec:.1f}s)"
                self._set_progress(f"{prefix} — 提交到所选动作后端...")

                def _cb(sub_msg: str, pfx: str = prefix) -> None:
                    self._set_progress(f"{pfx} — {sub_msg}")

                try:
                    clip = session.generate(
                        prompt_en=sp.prompt_en,
                        duration_sec=sp.duration_sec,
                        seed=seg_seed,
                        title=sp.title,
                        cancel_event=self.cancel_event,
                        progress_callback=_cb,
                    )
                    clip.speed = sp.speed
                    clip.blend_frames = sp.blend_frames
                    clip.blend_mode = sp.blend_mode
                    clip.align_position = sp.align_position
                    clip.align_yaw = sp.align_yaw
                    generated.append(clip)
                    if session.switched and not any("已切换备用" in w for w in warnings):
                        label="魔搭创空间" if session.config.backend==ms.BACKEND else "本地推理"
                        warnings.append(f"HF 配额不足，已切换备用后端（{label}）；后续片段继续使用该后端。")
                except T2MClientError as exc:
                    # If we already generated at least 1 segment before hitting quota/network failure,
                    # preserve the completed segments and report a clear warning instead of losing everything!
                    if generated:
                        warnings.append(f"第 {idx + 1}/{total_n} 段 [{sp.title}] 生成中断（已保留前 {len(generated)} 段）：{exc}")
                        break
                    raise

            if self.cancel_event.is_set():
                return

            job_res = T2MJobResult(
                summary=summary,
                clips=generated,
                warnings=warnings,
                elapsed_sec=round(time.time() - t0, 2),
                cache_dir=cache_dir,
            )
            with self._lock:
                self.result = job_res
                self.done = True
        except Exception as exc:
            with self._lock:
                self.error = str(exc)
                self.done = True

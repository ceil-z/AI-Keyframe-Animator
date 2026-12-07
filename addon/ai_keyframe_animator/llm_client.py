"""Zero-dependency OpenAI-compatible LLM client, multi-segment long-animation orchestrator,
JSON extractor/repairer, and schema validator.

Uses only Python standard library (`urllib.request`, `json`, `threading`, `ssl`, `re`)
so the Blender addon works immediately without pip installs.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from .compat import check_online_access_allowed, is_local_url
from .net_utils import build_ssl_context
from .presets import PROVIDER_PRESETS
from .prompt_engine import (
    build_beat_outline_messages,
    build_messages,
    build_refine_messages,
    build_segment_messages,
)


VALID_TARGET_TYPES = {
    "humanoid_pose",
    "pose_bone",
    "bone_layer_refine",
}

TARGET_TYPE_ALIASES = {
    "humanoid": "humanoid_pose",
    "biped": "humanoid_pose",
    "character_pose": "humanoid_pose",
    "full_body": "humanoid_pose",
    "bone": "pose_bone",
    "posebone": "pose_bone",
    "pose": "pose_bone",
    "refine": "bone_layer_refine",
    "layer_refine": "bone_layer_refine",
    "bone_refine": "bone_layer_refine",
    "detail_repair": "bone_layer_refine",
}

VALID_INTERPOLATIONS = {
    "CONSTANT",
    "LINEAR",
    "BEZIER",
    "SINE",
    "QUAD",
    "CUBIC",
    "QUART",
    "QUINT",
    "EXPO",
    "CIRC",
    "BACK",
    "BOUNCE",
    "ELASTIC",
}

VALID_EASINGS = {
    "AUTO",
    "EASE_IN",
    "EASE_OUT",
    "EASE_IN_OUT",
}

VALID_HANDLE_TYPES = {
    "FREE",
    "VECTOR",
    "ALIGNED",
    "AUTO",
    "AUTO_CLAMPED",
}


class LLMClientError(Exception):
    """Raised when an LLM request or response parsing fails."""


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    timeout: float = 180.0
    temperature: float = 0.4
    max_tokens: int = 16384
    use_json_mode: bool = True
    reasoning_effort: str = "AUTO"  # AUTO | NONE | LOW | MEDIUM | HIGH
    extra_headers: Dict[str, str] = field(default_factory=dict)


@dataclass
class LLMResult:
    plan: Dict[str, Any]
    raw_content: str
    warnings: List[str] = field(default_factory=list)
    usage: Dict[str, Any] = field(default_factory=dict)
    elapsed_sec: float = 0.0
    model_used: str = ""
    segments_generated: int = 1


def normalize_chat_completions_url(base_url: str) -> str:
    """Normalize a provider Base URL to its OpenAI-compatible `/chat/completions` URL."""
    url = (base_url or "").strip().rstrip("/")
    if not url:
        raise LLMClientError("API Base URL 不能为空，请在插件偏好设置或面板中填写。")
    if not (url.startswith("http://") or url.startswith("https://")):
        url = "https://" + url
    if url.endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


def resolve_api_key(configured_key: str, provider_id: str) -> str:
    """Resolve API key from addon preferences or environment variable fallback."""
    key = (configured_key or "").strip()
    if key:
        return key
    preset = PROVIDER_PRESETS.get(provider_id, {})
    env_var = preset.get("env_var", "")
    if env_var and os.environ.get(env_var):
        return os.environ[env_var].strip()
    if os.environ.get("AI_ANIMATOR_API_KEY"):
        return os.environ["AI_ANIMATOR_API_KEY"].strip()
    if os.environ.get("DEEPSEEK_API_KEY") and provider_id in {"DEEPSEEK_OFFICIAL", "CUSTOM"}:
        return os.environ["DEEPSEEK_API_KEY"].strip()
    return ""


def _resolve_reasoning_effort(model_name: str, configured: str) -> Optional[str]:
    """Determine `reasoning_effort` payload value for the target model.

    Note: DeepSeek V4.1 Flash (`deepseek-flash`) defaults to high reasoning effort,
    which can consume `max_tokens` inside `reasoning_content` or emit empty `content`
    under `json_object` mode. Setting `reasoning_effort="low"` in AUTO mode keeps
    fast, accurate 3D planning while guaranteeing valid JSON `content`.
    """
    eff = (configured or "AUTO").strip().upper()
    if eff in {"NONE", "LOW", "MEDIUM", "HIGH"}:
        return eff.lower()
    # AUTO mode
    lname = (model_name or "").lower()
    if "deepseek-flash" in lname or "v4.1-flash" in lname or "v4-1-flash" in lname or "v4-flash" in lname:
        return "low"
    return None


def _strip_reasoning_tags(text: str) -> str:
    """Remove `<think>...</think>` blocks emitted by reasoning models."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


def _strip_json_comments_and_fixes(json_str: str) -> str:
    """Remove JS-style comments, trailing commas, and unary `+` before numbers outside strings."""
    result: List[str] = []
    in_str = False
    escape = False
    n = len(json_str)
    i = 0
    while i < n:
        ch = json_str[i]
        if in_str:
            result.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            i += 1
            continue

        if ch == '"':
            in_str = True
            result.append(ch)
            i += 1
            continue

        # Single-line comment // ...
        if ch == "/" and i + 1 < n and json_str[i + 1] == "/":
            i += 2
            while i < n and json_str[i] not in "\r\n":
                i += 1
            continue

        # Multi-line comment /* ... */
        if ch == "/" and i + 1 < n and json_str[i + 1] == "*":
            i += 2
            while i + 1 < n and not (json_str[i] == "*" and json_str[i + 1] == "/"):
                i += 1
            i += 2
            continue

        # Trailing comma before '}' or ']'
        if ch == ",":
            j = i + 1
            while j < n and json_str[j] in " \t\r\n":
                j += 1
            if j < n and json_str[j] in "}]":
                i += 1
                continue

        # Unary '+' before numeric digit (e.g. [+15.0, -5.0])
        if ch == "+" and i + 1 < n and json_str[i + 1].isdigit():
            prev_non_ws = ""
            for prev_ch in reversed(result):
                if prev_ch not in " \t\r\n":
                    prev_non_ws = prev_ch
                    break
            if prev_non_ws in {":", "[", ",", ""}:
                i += 1
                continue

        result.append(ch)
        i += 1
    return "".join(result)


def _extract_balanced_json_objects(text: str) -> List[str]:
    """Find all top-level balanced JSON objects `{...}` in arbitrary text."""
    objs: List[str] = []
    n = len(text)
    i = 0
    while i < n:
        start = text.find("{", i)
        if start == -1:
            break
        depth = 0
        in_str = False
        escape = False
        end = -1
        for idx in range(start, n):
            ch = text[idx]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = idx + 1
                    break
        if end != -1:
            objs.append(text[start:end])
            i = end
        else:
            break
    return objs


def extract_json_from_text(raw_text: str) -> Dict[str, Any]:
    """Extract and parse a JSON object from LLM text output robustly."""
    if not raw_text or not raw_text.strip():
        raise LLMClientError("模型返回了空内容，未能解析出关键帧数据。")

    cleaned = _strip_reasoning_tags(raw_text)

    candidates: List[str] = [cleaned]
    for match in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE):
        block = match.group(1).strip()
        if block:
            candidates.append(block)
    candidates.extend(_extract_balanced_json_objects(cleaned))

    parsed_dicts: List[Dict[str, Any]] = []
    last_err: Optional[Exception] = None
    for cand in candidates:
        for attempt in (cand, _strip_json_comments_and_fixes(cand)):
            try:
                parsed = json.loads(attempt)
                if isinstance(parsed, dict):
                    parsed_dicts.append(parsed)
                    break
            except Exception as exc:
                last_err = exc

    if parsed_dicts:
        # Prefer objects that actually contain "tracks" or "segments"
        for d in parsed_dicts:
            if "tracks" in d or "segments" in d:
                return d
        return parsed_dicts[0]

    snippet = cleaned[:260].replace("\n", " ")
    raise LLMClientError(f"无法将模型输出解析为合法 JSON（{last_err}）。返回片段: {snippet}")


def _to_finite_float(val: Any, field_name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise LLMClientError(f"字段 `{field_name}` 需要数值，实际得到: {val!r}")
    f = float(val)
    if not math.isfinite(f):
        raise LLMClientError(f"字段 `{field_name}` 包含非有限数值 (NaN/Inf): {val!r}")
    return f


def _to_float_vec(val: Any, length: int, field_name: str) -> List[float]:
    if not isinstance(val, (list, tuple)) or len(val) != length:
        raise LLMClientError(f"字段 `{field_name}` 需要长度为 {length} 的数组，实际得到: {val!r}")
    return [_to_finite_float(v, f"{field_name}[{i}]") for i, v in enumerate(val)]


def validate_and_normalize_plan(raw_plan: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Validate and normalize an AI animation plan dictionary."""
    warnings: List[str] = []
    if not isinstance(raw_plan, dict):
        raise LLMClientError("动画方案顶层必须是 JSON 对象。")

    tracks_raw = raw_plan.get("tracks")
    if not isinstance(tracks_raw, list) or len(tracks_raw) == 0:
        raise LLMClientError("动画方案中缺少有效的 `tracks` 轨道数组（或轨道为空）。")

    norm_tracks: List[Dict[str, Any]] = []
    for t_idx, tr in enumerate(tracks_raw):
        if not isinstance(tr, dict):
            warnings.append(f"跳过第 {t_idx + 1} 条非对象格式的轨道。")
            continue

        raw_type = str(tr.get("target_type", "")).strip().lower()
        target_type = TARGET_TYPE_ALIASES.get(raw_type, raw_type)
        if not target_type:
            target_type = "pose_bone" if tr.get("bone_name") else "humanoid_pose"
        if target_type not in VALID_TARGET_TYPES:
            warnings.append(f"轨道 #{t_idx + 1} 的 target_type `{raw_type}` 不是骨骼轨道（当前为纯骨骼专版），已跳过。")
            continue

        object_name = str(tr.get("object_name", "") or tr.get("object", "")).strip()
        if not object_name:
            warnings.append(f"轨道 #{t_idx + 1} 缺少 `object_name`，已跳过。")
            continue

        bone_name = str(tr.get("bone_name", "") or tr.get("bone", "")).strip()
        if target_type == "pose_bone" and not bone_name:
            warnings.append(f"骨骼轨道 #{t_idx + 1} ({object_name}) 缺少 `bone_name`，已跳过。")
            continue

        default_mode = "delta"
        mode = str(tr.get("mode", default_mode)).strip().lower()
        if mode not in {"delta", "absolute"}:
            warnings.append(f"轨道 `{object_name}` 的 mode `{mode}` 无效，已回退为 `{default_mode}`。")
            mode = default_mode

        cyclic = bool(tr.get("cyclic", False))

        kfs_raw = tr.get("keyframes")
        if not isinstance(kfs_raw, list) or len(kfs_raw) == 0:
            warnings.append(f"轨道 `{object_name}` ({bone_name or target_type}) 没有关键帧，已跳过。")
            continue

        norm_kfs: List[Dict[str, Any]] = []
        for k_idx, kf in enumerate(kfs_raw):
            if not isinstance(kf, dict):
                warnings.append(f"轨道 `{object_name}` 第 {k_idx + 1} 帧格式错误，已跳过。")
                continue
            if "frame" not in kf:
                warnings.append(f"轨道 `{object_name}` 第 {k_idx + 1} 帧缺少 `frame`，已跳过。")
                continue
            try:
                frame = _to_finite_float(kf["frame"], "frame")
            except LLMClientError as exc:
                warnings.append(str(exc))
                continue

            interp = str(kf.get("interpolation", "BEZIER")).strip().upper()
            if interp not in VALID_INTERPOLATIONS:
                warnings.append(f"帧 {frame} 的插值类型 `{interp}` 无效，已回退为 BEZIER。")
                interp = "BEZIER"

            easing = str(kf.get("easing", "AUTO")).strip().upper()
            if easing not in VALID_EASINGS:
                easing = "AUTO"

            handle_type = str(kf.get("handle_type", "AUTO_CLAMPED")).strip().upper()
            if handle_type not in VALID_HANDLE_TYPES:
                handle_type = "AUTO_CLAMPED"

            nkf: Dict[str, Any] = {
                "frame": frame,
                "interpolation": interp,
                "easing": easing,
                "handle_type": handle_type,
            }

            try:
                if target_type == "humanoid_pose":
                    if "hips_offset" in kf and kf["hips_offset"] is not None:
                        nkf["hips_offset"] = _to_float_vec(kf["hips_offset"], 3, "hips_offset")
                    for scalar_f in (
                        "hips_yaw", "hips_pitch", "hips_roll",
                        "spine_lean", "spine_twist", "spine_tilt",
                        "head_nod", "head_turn", "head_tilt",
                    ):
                        if scalar_f in kf and kf[scalar_f] is not None:
                            nkf[scalar_f] = _to_finite_float(kf[scalar_f], scalar_f)
                    if "grounded" in kf and kf["grounded"] is not None:
                        nkf["grounded"] = bool(kf["grounded"])
                    if kf.get("ground_contact"):
                        gc = str(kf["ground_contact"]).strip().lower()
                        if gc in {"feet", "hands", "auto", "none"}:
                            nkf["ground_contact"] = gc
                    for arm_key in ("left_arm", "right_arm"):
                        if isinstance(kf.get(arm_key), dict):
                            clean_arm: Dict[str, float] = {}
                            for ak in ("raise_front", "raise_side", "twist", "elbow_bend", "wrist_bend", "wrist_twist", "shoulder_lift"):
                                if ak in kf[arm_key] and kf[arm_key][ak] is not None:
                                    clean_arm[ak] = _to_finite_float(kf[arm_key][ak], f"{arm_key}.{ak}")
                            if clean_arm:
                                nkf[arm_key] = clean_arm
                    for leg_key in ("left_leg", "right_leg"):
                        if isinstance(kf.get(leg_key), dict):
                            clean_leg: Dict[str, float] = {}
                            for lk in ("swing_front", "spread_side", "turn_out", "knee_bend", "foot_pitch"):
                                if lk in kf[leg_key] and kf[leg_key][lk] is not None:
                                    clean_leg[lk] = _to_finite_float(kf[leg_key][lk], f"{leg_key}.{lk}")
                            if clean_leg:
                                nkf[leg_key] = clean_leg
                    for hp_key in ("left_hand_pose", "right_hand_pose"):
                        if kf.get(hp_key):
                            hp_val = str(kf[hp_key]).strip().lower()
                            if hp_val in {"relaxed", "fist", "open", "point", "snap_ready", "snap_done"}:
                                nkf[hp_key] = hp_val

                elif target_type == "bone_layer_refine":
                    if "hips_dz_m" in kf and kf["hips_dz_m"] is not None:
                        nkf["hips_dz_m"] = _to_finite_float(kf["hips_dz_m"], "hips_dz_m")
                    if "hips_offset" in kf and kf["hips_offset"] is not None:
                        nkf["hips_offset"] = _to_float_vec(kf["hips_offset"], 3, "hips_offset")
                    for scalar_d in (
                        "hips_yaw_delta", "hips_pitch_delta", "hips_roll_delta",
                        "spine_lean_delta", "spine_twist_delta", "spine_tilt_delta",
                        "head_nod_delta", "head_turn_delta", "head_tilt_delta",
                    ):
                        if scalar_d in kf and kf[scalar_d] is not None:
                            nkf[scalar_d] = _to_finite_float(kf[scalar_d], scalar_d)
                    for arm_key in ("left_arm", "right_arm"):
                        if isinstance(kf.get(arm_key), dict):
                            clean_arm_d: Dict[str, float] = {}
                            for ak in (
                                "raise_front_delta", "raise_side_delta", "twist_delta",
                                "elbow_bend_delta", "wrist_bend_delta", "wrist_twist_delta",
                                "shoulder_lift_delta",
                            ):
                                if ak in kf[arm_key] and kf[arm_key][ak] is not None:
                                    clean_arm_d[ak] = _to_finite_float(kf[arm_key][ak], f"{arm_key}.{ak}")
                            if clean_arm_d:
                                nkf[arm_key] = clean_arm_d
                    for leg_key in ("left_leg", "right_leg"):
                        if isinstance(kf.get(leg_key), dict):
                            clean_leg_d: Dict[str, float] = {}
                            for lk in (
                                "swing_front_delta", "spread_side_delta", "turn_out_delta",
                                "knee_bend_delta", "foot_pitch_delta",
                            ):
                                if lk in kf[leg_key] and kf[leg_key][lk] is not None:
                                    clean_leg_d[lk] = _to_finite_float(kf[leg_key][lk], f"{leg_key}.{lk}")
                            if clean_leg_d:
                                nkf[leg_key] = clean_leg_d
                    for hp_key in ("left_hand_pose", "right_hand_pose"):
                        if kf.get(hp_key):
                            hp_val = str(kf[hp_key]).strip().lower()
                            if hp_val in {"relaxed", "fist", "open", "point", "snap_ready", "snap_done"}:
                                nkf[hp_key] = hp_val
                    if isinstance(kf.get("bone_deltas"), dict):
                        clean_bd: Dict[str, List[float]] = {}
                        for bname, bvec in kf["bone_deltas"].items():
                            clean_bd[str(bname)] = _to_float_vec(bvec, 3, f"bone_deltas.{bname}")
                        if clean_bd:
                            nkf["bone_deltas"] = clean_bd

                elif target_type == "pose_bone":
                    if "location" in kf and kf["location"] is not None:
                        nkf["location"] = _to_float_vec(kf["location"], 3, "location")
                    if "location_world_delta" in kf and kf["location_world_delta"] is not None:
                        nkf["location_world_delta"] = _to_float_vec(kf["location_world_delta"], 3, "location_world_delta")

                    rot_deg = kf.get("rotation_deg")
                    if rot_deg is None and "rotation_euler_deg" in kf:
                        rot_deg = kf["rotation_euler_deg"]
                    if rot_deg is None and "rotation" in kf and isinstance(kf["rotation"], (list, tuple)) and len(kf["rotation"]) == 3:
                        rot_deg = kf["rotation"]
                    if rot_deg is not None:
                        nkf["rotation_deg"] = _to_float_vec(rot_deg, 3, "rotation_deg")

                    if "rotation_world_deg" in kf and kf["rotation_world_deg"] is not None:
                        nkf["rotation_world_deg"] = _to_float_vec(kf["rotation_world_deg"], 3, "rotation_world_deg")

                    if "rotation_quaternion" in kf and kf["rotation_quaternion"] is not None:
                        nkf["rotation_quaternion"] = _to_float_vec(kf["rotation_quaternion"], 4, "rotation_quaternion")

                    if "scale" in kf and kf["scale"] is not None:
                        nkf["scale"] = _to_float_vec(kf["scale"], 3, "scale")
            except LLMClientError as exc:
                warnings.append(f"轨道 `{object_name}` 帧 {frame} 数据校验异常: {exc}")
                continue

            meta_keys = {"frame", "interpolation", "easing", "handle_type"}
            if any(k not in meta_keys for k in nkf.keys()):
                norm_kfs.append(nkf)
            else:
                warnings.append(f"轨道 `{object_name}` 帧 {frame} 未包含有效动画属性，已忽略。")

        if not norm_kfs:
            continue

        # Sort chronologically and deduplicate identical frames (merging fields cleanly)
        norm_kfs.sort(key=lambda item: item["frame"])
        dedup_kfs: List[Dict[str, Any]] = []
        for kf in norm_kfs:
            if dedup_kfs and abs(dedup_kfs[-1]["frame"] - kf["frame"]) < 1e-3:
                merged = dict(dedup_kfs[-1])
                if "values" in merged and "values" in kf:
                    merged_vals = dict(merged["values"])
                    merged_vals.update(kf["values"])
                    merged.update(kf)
                    merged["values"] = merged_vals
                else:
                    merged.update(kf)
                dedup_kfs[-1] = merged
            else:
                dedup_kfs.append(kf)

        track_obj: Dict[str, Any] = {
            "target_type": target_type,
            "object_name": object_name,
            "mode": mode,
            "cyclic": cyclic,
            "keyframes": dedup_kfs,
        }
        if bone_name:
            track_obj["bone_name"] = bone_name
        if target_type == "bone_layer_refine":
            if tr.get("body_mask"):
                track_obj["body_mask"] = str(tr["body_mask"]).strip().upper()
            if tr.get("fade_frames") is not None:
                try:
                    track_obj["fade_frames"] = max(0, int(tr["fade_frames"]))
                except Exception:
                    pass
        norm_tracks.append(track_obj)

    if not norm_tracks:
        raise LLMClientError("解析完成，但没有得到任何可写入的有效动画轨道。")

    normalized: Dict[str, Any] = {
        "summary": str(raw_plan.get("summary", "AI 关键帧动画方案")).strip(),
        "fps": raw_plan.get("fps"),
        "frame_range": raw_plan.get("frame_range"),
        "tracks": norm_tracks,
    }
    return normalized, warnings


RETRYABLE_HTTP_STATUSES = {408, 429, 500, 502, 503, 504}


def _http_post_json(
    url: str,
    payload: Dict[str, Any],
    headers: Dict[str, str],
    timeout: float,
    cancel_event: Optional[threading.Event] = None,
    max_retries: int = 3,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Perform a resilient JSON POST request with automatic retry on transient SSL/network/5xx errors."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_headers = dict(headers)
    req_headers.setdefault("Connection", "close")
    is_https = url.startswith("https://")

    for attempt in range(max_retries + 1):
        if cancel_event and cancel_event.is_set():
            raise LLMClientError("请求已取消。")

        ctx = build_ssl_context(force_tls12=(attempt % 2 == 1)) if is_https else None
        req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                resp_bytes = resp.read()
                text = resp_bytes.decode("utf-8", errors="replace")
                return json.loads(text)

        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            status = exc.code
            detail = err_body[:400].strip()

            if status in RETRYABLE_HTTP_STATUSES and attempt < max_retries:
                delay = 1.5 * (2 ** attempt)
                if progress_cb:
                    progress_cb(f"接口临时繁忙 (HTTP {status})，{delay:.1f}s 后自动重试 ({attempt + 2}/{max_retries + 1})...")
                if cancel_event:
                    if cancel_event.wait(delay):
                        raise LLMClientError("请求已取消。") from exc
                else:
                    time.sleep(delay)
                continue

            if status == 401:
                raise LLMClientError(f"认证失败 (HTTP 401)：请检查 API Key 是否正确。详情: {detail}") from exc
            if status == 403:
                raise LLMClientError(f"权限不足或账号受限 (HTTP 403)。详情: {detail}") from exc
            if status == 404:
                raise LLMClientError(f"接口地址或模型名称不存在 (HTTP 404)：请检查 Base URL 和 Model ID。详情: {detail}") from exc
            if status == 429:
                raise LLMClientError(f"请求频率受限或余额不足 (HTTP 429)。详情: {detail}") from exc
            raise LLMClientError(f"API 请求失败 (HTTP {status})：{detail or exc.reason}") from exc

        except (
            ssl.SSLError,
            http.client.HTTPException,
            ConnectionError,
            TimeoutError,
            socket.timeout,
            urllib.error.URLError,
            OSError,
        ) as exc:
            if attempt < max_retries:
                delay = 1.5 * (2 ** attempt)
                if progress_cb:
                    progress_cb(f"网络/TLS 瞬时中断，{delay:.1f}s 后自动重试 ({attempt + 2}/{max_retries + 1})...")
                if cancel_event:
                    if cancel_event.wait(delay):
                        raise LLMClientError("请求已取消。") from exc
                else:
                    time.sleep(delay)
                continue
            if isinstance(exc, (TimeoutError, socket.timeout)):
                raise LLMClientError(
                    f"请求超时（>{timeout}s），已自动重试 {max_retries} 次仍未成功。可调大超时时间或减小单段帧跨度。"
                ) from exc
            raise LLMClientError(f"网络/SSL 传输中断（已重试 {max_retries} 次），无法访问 {url}：{exc}") from exc

        except json.JSONDecodeError as exc:
            if attempt < max_retries:
                delay = 1.5 * (2 ** attempt)
                if cancel_event:
                    if cancel_event.wait(delay):
                        raise LLMClientError("请求已取消。") from exc
                else:
                    time.sleep(delay)
                continue
            raise LLMClientError(f"服务端返回的不是合法 JSON 响应：{exc}") from exc

    raise LLMClientError("网络请求未能完成。")


def call_chat_completion(
    config: LLMConfig,
    messages: List[Dict[str, str]],
    cancel_event: Optional[threading.Event] = None,
    override_reasoning_effort: Optional[str] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[str, Dict[str, Any], str, str]:
    """Call an OpenAI-compatible `/chat/completions` endpoint.

    Returns `(content, usage, model_used, finish_reason)`.
    """
    url = normalize_chat_completions_url(config.base_url)
    allowed, reason = check_online_access_allowed(url)
    if not allowed:
        raise LLMClientError(reason)

    if not config.model or not config.model.strip():
        raise LLMClientError("模型名称 (Model ID) 不能为空。")

    if not config.api_key and not is_local_url(url):
        raise LLMClientError("API Key 未配置：请在偏好设置中填写 API Key，或设置对应环境变量。")

    if cancel_event and cancel_event.is_set():
        raise LLMClientError("请求已取消。")

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Blender-AI-Keyframe-Animator/1.0",
    }
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    if config.extra_headers:
        headers.update(config.extra_headers)

    model_name = config.model.strip()
    is_pure_reasoning_model = any(
        kw in model_name.lower() for kw in ("reasoner", "deepseek-r1", "o1-", "o3-", "qwq")
    )

    payload: Dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "max_tokens": int(config.max_tokens),
        "stream": False,
    }
    if not is_pure_reasoning_model:
        payload["temperature"] = float(config.temperature)
    if config.use_json_mode and not is_pure_reasoning_model:
        payload["response_format"] = {"type": "json_object"}

    eff = override_reasoning_effort or _resolve_reasoning_effort(model_name, config.reasoning_effort)
    if eff is not None and not is_pure_reasoning_model:
        payload["reasoning_effort"] = eff

    # Send request with automatic compatibility fallback for optional fields
    resp = None
    for _attempt in range(3):
        try:
            resp = _http_post_json(
                url,
                payload,
                headers,
                config.timeout,
                cancel_event=cancel_event,
                progress_cb=progress_cb,
            )
            break
        except LLMClientError as exc:
            err_msg = str(exc).lower()
            if "http 400" in err_msg or "invalid" in err_msg or "unsupported" in err_msg:
                if "reasoning_effort" in payload and ("reasoning_effort" in err_msg or "unknown" in err_msg or "extra" in err_msg):
                    payload.pop("reasoning_effort", None)
                    continue
                if "response_format" in payload and ("response_format" in err_msg or "json_object" in err_msg or "http 400" in err_msg):
                    payload.pop("response_format", None)
                    continue
            raise

    if resp is None:
        raise LLMClientError("未能获取有效的 API 响应。")

    if cancel_event and cancel_event.is_set():
        raise LLMClientError("请求已取消。")

    choices = resp.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMClientError(f"模型响应缺少 `choices` 字段：{str(resp)[:300]}")

    choice0 = choices[0] or {}
    finish_reason = str(choice0.get("finish_reason") or "")
    msg = choice0.get("message", {}) or {}
    content = str(msg.get("content") or "")
    usage = resp.get("usage") or {}
    model_used = str(resp.get("model") or model_name)

    # IMPORTANT: Do NOT blindly treat English reasoning_content as JSON!
    # Only fall back if reasoning_content actually contains a JSON object with "tracks".
    if not content.strip() and msg.get("reasoning_content"):
        rc = str(msg["reasoning_content"])
        if '"tracks"' in rc:
            content = rc

    return content, usage, model_used, finish_reason


def _accumulate_usage(total: Dict[str, Any], delta: Dict[str, Any]) -> None:
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        if isinstance(delta.get(key), int):
            total[key] = int(total.get(key, 0)) + int(delta[key])


def request_animation_plan(
    config: LLMConfig,
    messages: List[Dict[str, str]],
    cancel_event: Optional[threading.Event] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> LLMResult:
    """Execute a single LLM call with automatic recovery if reasoning exhausts content."""
    t0 = time.monotonic()
    total_usage: Dict[str, Any] = {}

    content, usage, model_used, finish_reason = call_chat_completion(
        config=config,
        messages=messages,
        cancel_event=cancel_event,
        progress_cb=progress_cb,
    )
    _accumulate_usage(total_usage, usage)

    # Automatic recovery if reasoning consumed budget or emitted empty content
    if not content.strip() or finish_reason == "length":
        needs_retry = not content.strip()
        if not needs_retry:
            try:
                extract_json_from_text(content)
            except LLMClientError:
                needs_retry = True

        if needs_retry and not (cancel_event and cancel_event.is_set()):
            # Retry with reasoning_effort="none" so 100% of max_tokens goes directly to JSON output!
            content2, usage2, model_used, finish_reason2 = call_chat_completion(
                config=config,
                messages=messages,
                cancel_event=cancel_event,
                override_reasoning_effort="none",
                progress_cb=progress_cb,
            )
            _accumulate_usage(total_usage, usage2)
            if content2.strip():
                content = content2
                finish_reason = finish_reason2

    if not content.strip():
        raise LLMClientError(
            f"模型返回了空内容（finish_reason={finish_reason!r}）。"
            "请调大偏好设置中的“最大输出 Token”（建议 ≥ 16384），或将“思考强度”设为“关闭(none)”或“低(low)”。"
        )

    raw_plan = extract_json_from_text(content)
    plan, warnings = validate_and_normalize_plan(raw_plan)
    if finish_reason == "length":
        warnings.append("提示：模型输出触及最大 Token 上限，已启用自动容错解析；超长动作建议保持开启“长动画自动分段”。")
    elapsed = round(time.monotonic() - t0, 2)
    return LLMResult(
        plan=plan,
        raw_content=content,
        warnings=warnings,
        usage=total_usage,
        elapsed_sec=elapsed,
        model_used=model_used,
        segments_generated=1,
    )


def _build_uniform_segments(
    frame_start: int,
    frame_end: int,
    max_segment_frames: int,
    user_prompt: str,
) -> List[Dict[str, Any]]:
    """Deterministic fallback segment splitter if the Director Beat Planner fails."""
    total = frame_end - frame_start
    n_segs = max(2, int(math.ceil(total / float(max(24, max_segment_frames)))))
    step = total / float(n_segs)
    segs: List[Dict[str, Any]] = []
    for i in range(n_segs):
        s = frame_start if i == 0 else int(round(frame_start + i * step))
        e = frame_end if i == n_segs - 1 else int(round(frame_start + (i + 1) * step))
        if e <= s:
            e = min(frame_end, s + 1)
        segs.append(
            {
                "frame_start": s,
                "frame_end": e,
                "title": f"第 {i + 1}/{n_segs} 段 (帧 {s}~{e})",
                "description": f"执行整体描述中对应时间段 [帧 {s}~{e}] 的动作部分：{user_prompt.strip()}",
                "end_pose_note": "",
            }
        )
    return segs


def _plan_long_animation_beats(
    config: LLMConfig,
    user_prompt: str,
    scene_context: Dict[str, Any],
    frame_start: int,
    frame_end: int,
    max_segment_frames: int,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    """Phase 1: Ask the LLM Director to split a long animation into coherent story beats."""
    beat_msgs = build_beat_outline_messages(
        user_prompt=user_prompt,
        scene_context=scene_context,
        frame_start=frame_start,
        frame_end=frame_end,
        max_segment_frames=max_segment_frames,
    )
    beat_cfg = LLMConfig(
        base_url=config.base_url,
        api_key=config.api_key,
        model=config.model,
        timeout=min(config.timeout, 60.0),
        temperature=0.2,
        max_tokens=2048,
        use_json_mode=config.use_json_mode,
        reasoning_effort="NONE",  # Director beat planning should be ultra-fast & concise
        extra_headers=dict(config.extra_headers),
    )
    usage: Dict[str, Any] = {}
    try:
        content, usage, _, _ = call_chat_completion(
            config=beat_cfg,
            messages=beat_msgs,
            cancel_event=cancel_event,
            override_reasoning_effort="none",
        )
        parsed = extract_json_from_text(content)
        raw_segs = parsed.get("segments")
        if not isinstance(raw_segs, list) or len(raw_segs) < 2:
            raise LLMClientError("invalid segments")

        clean_segs: List[Dict[str, Any]] = []
        cursor = frame_start
        for idx, seg in enumerate(raw_segs):
            if not isinstance(seg, dict):
                continue
            s = cursor
            e = int(round(float(seg.get("frame_end", frame_end))))
            if idx == len(raw_segs) - 1:
                e = frame_end
            else:
                e = max(s + 10, min(frame_end - 10, e))
            if e <= s:
                continue
            # If a single beat still exceeds max_segment_frames * 1.35, split it cleanly
            if (e - s) > int(max_segment_frames * 1.35):
                sub_n = int(math.ceil((e - s) / float(max_segment_frames)))
                sub_step = (e - s) / float(sub_n)
                for k in range(sub_n):
                    ss = s if k == 0 else int(round(s + k * sub_step))
                    se = e if k == sub_n - 1 else int(round(s + (k + 1) * sub_step))
                    clean_segs.append(
                        {
                            "frame_start": ss,
                            "frame_end": se,
                            "title": f"{seg.get('title', '段落')} ({k + 1}/{sub_n})",
                            "description": str(seg.get("description", user_prompt)).strip(),
                            "end_pose_note": str(seg.get("end_pose_note", "")).strip(),
                        }
                    )
            else:
                clean_segs.append(
                    {
                        "frame_start": s,
                        "frame_end": e,
                        "title": str(seg.get("title", f"第 {idx + 1} 段")).strip(),
                        "description": str(seg.get("description", user_prompt)).strip(),
                        "end_pose_note": str(seg.get("end_pose_note", "")).strip(),
                    }
                )
            cursor = e
            if cursor >= frame_end:
                break

        if not clean_segs:
            raise LLMClientError("empty cleaned segments")
        clean_segs[0]["frame_start"] = frame_start
        clean_segs[-1]["frame_end"] = frame_end
        return str(parsed.get("summary", "")).strip(), clean_segs, usage
    except Exception:
        return "", _build_uniform_segments(frame_start, frame_end, max_segment_frames, user_prompt), usage


def _extract_segment_end_pose(plan: Dict[str, Any], carry_pose: Dict[str, Any]) -> Dict[str, Any]:
    """Build a compact snapshot of every track's latest state for seamless next-segment continuity."""
    updated = dict(carry_pose)
    meta_skip = {"frame", "interpolation", "easing", "handle_type"}
    for tr in plan.get("tracks", []):
        kfs = tr.get("keyframes") or []
        if not kfs:
            continue
        key = f"{tr['target_type']}|{tr['object_name']}|{tr.get('bone_name', '')}"
        last_kf = kfs[-1]
        entry = dict(updated.get(key, {}))
        entry["mode"] = tr["mode"]
        for k, v in last_kf.items():
            if k not in meta_skip:
                entry[k] = v
        updated[key] = entry
    return updated


def merge_segment_plans(
    segment_plans: List[Dict[str, Any]],
    overall_summary: str,
    frame_start: int,
    frame_end: int,
    fps: Any,
) -> Dict[str, Any]:
    """Merge multiple contiguous segment plans into one seamless unified animation plan."""
    merged_by_key: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    order: List[Tuple[str, str, str]] = []

    for seg_plan in segment_plans:
        for tr in seg_plan.get("tracks", []):
            key = (tr["target_type"], tr["object_name"], tr.get("bone_name", ""))
            if key not in merged_by_key:
                order.append(key)
                merged_by_key[key] = {
                    "target_type": tr["target_type"],
                    "object_name": tr["object_name"],
                    "mode": tr["mode"],
                    "cyclic": bool(tr.get("cyclic", False)),
                    "keyframes": [],
                }
                if tr.get("bone_name"):
                    merged_by_key[key]["bone_name"] = tr["bone_name"]

            dst = merged_by_key[key]
            dst["cyclic"] = dst["cyclic"] or bool(tr.get("cyclic", False))
            for kf in tr.get("keyframes", []):
                f = max(float(frame_start), min(float(frame_end), float(kf["frame"])))
                kf_copy = dict(kf)
                kf_copy["frame"] = f
                dst["keyframes"].append(kf_copy)

    final_tracks: List[Dict[str, Any]] = []
    for key in order:
        tr = merged_by_key[key]
        kfs = sorted(tr["keyframes"], key=lambda item: item["frame"])
        # Deduplicate seam boundary frames cleanly (preferring the incoming/previous end pose or merging fields)
        dedup: List[Dict[str, Any]] = []
        for kf in kfs:
            if dedup and abs(dedup[-1]["frame"] - kf["frame"]) < 1e-3:
                # Keep previous segment's boundary pose values to avoid seam pop, but adopt outgoing interpolation!
                combined = dict(kf)
                for prop_k, prop_v in dedup[-1].items():
                    if prop_k not in {"interpolation", "easing", "handle_type"}:
                        combined[prop_k] = prop_v
                dedup[-1] = combined
            else:
                dedup.append(kf)
        tr["keyframes"] = dedup
        if dedup:
            final_tracks.append(tr)

    summaries = [overall_summary] if overall_summary else [
        p.get("summary", "") for p in segment_plans if p.get("summary")
    ]
    return {
        "summary": "；".join(s for s in summaries if s)[:280] or "多段无缝衔接 AI 关键帧动画",
        "fps": fps,
        "frame_range": [frame_start, frame_end],
        "tracks": final_tracks,
    }


def _generate_segment_with_autosplit(
    config: LLMConfig,
    full_user_prompt: str,
    seg_idx: int,
    total_segs: int,
    seg_start: int,
    seg_end: int,
    seg_title: str,
    seg_desc: str,
    next_preview: str,
    scene_context: Dict[str, Any],
    default_transform_mode: str,
    previous_end_pose: Optional[Dict[str, Any]],
    cancel_event: Optional[threading.Event],
    progress_cb: Optional[Callable[[str], None]],
    depth: int = 0,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[str], Dict[str, Any], str]:
    """Generate one segment; if it still fails due to length/parsing, auto-split in half recursively."""
    seg_msgs = build_segment_messages(
        full_user_prompt=full_user_prompt,
        segment_index=seg_idx,
        total_segments=total_segs,
        segment_start=seg_start,
        segment_end=seg_end,
        segment_title=seg_title,
        segment_description=seg_desc,
        next_segment_preview=next_preview,
        scene_context=scene_context,
        default_transform_mode=default_transform_mode,
        previous_end_pose=previous_end_pose,
    )
    try:
        res = request_animation_plan(
            config=config,
            messages=seg_msgs,
            cancel_event=cancel_event,
            progress_cb=progress_cb,
        )
        next_pose = _extract_segment_end_pose(res.plan, previous_end_pose or {})
        return [res.plan], next_pose, list(res.warnings), dict(res.usage), res.model_used
    except LLMClientError as exc:
        if cancel_event and cancel_event.is_set():
            raise
        # Recursive self-healing split if span >= 24 frames and depth < 2
        if depth < 2 and (seg_end - seg_start) >= 24:
            mid = (seg_start + seg_end) // 2
            if progress_cb:
                progress_cb(f"第 {seg_idx + 1}/{total_segs} 段较复杂，自动细分为 [{seg_start}~{mid}] + [{mid}~{seg_end}] 重试...")
            p1, pose1, w1, u1, m1 = _generate_segment_with_autosplit(
                config, full_user_prompt, seg_idx, total_segs,
                seg_start, mid, f"{seg_title}(前半)", seg_desc, f"接续至帧 {seg_end}",
                scene_context, default_transform_mode, previous_end_pose,
                cancel_event, progress_cb, depth + 1,
            )
            p2, pose2, w2, u2, m2 = _generate_segment_with_autosplit(
                config, full_user_prompt, seg_idx, total_segs,
                mid, seg_end, f"{seg_title}(后半)", seg_desc, next_preview,
                scene_context, default_transform_mode, pose1,
                cancel_event, progress_cb, depth + 1,
            )
            tot_u: Dict[str, Any] = {}
            _accumulate_usage(tot_u, u1)
            _accumulate_usage(tot_u, u2)
            return p1 + p2, pose2, w1 + w2, tot_u, (m2 or m1)
        raise exc


def request_smart_animation_plan(
    config: LLMConfig,
    user_prompt: str,
    scene_context: Dict[str, Any],
    apply_mode: str = "OVERWRITE_RANGE",
    default_transform_mode: str = "AUTO",
    history: Optional[List[Dict[str, str]]] = None,
    auto_chunk_long_anim: bool = True,
    chunk_frame_span: int = 96,
    cancel_event: Optional[threading.Event] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
    task_mode: str = "GENERATE_SIMPLE",
    body_mask: str = "AUTO",
    fade_frames: int = 8,
) -> LLMResult:
    """High-level skeletal animation generator & non-destructive mocap detail refiner."""
    t0 = time.monotonic()
    sc = scene_context.get("scene", {})
    fr = sc.get("target_frame_range", [1, 48])
    frame_start, frame_end = int(fr[0]), int(fr[1])
    total_span = max(0, frame_end - frame_start)

    # Mode A: Fast single-shot Non-Destructive Layer Refinement on top of existing mocap!
    if (task_mode or "").strip().upper() == "REFINE_LAYER":
        if progress_cb:
            progress_cb(f"正在调用 {config.model} 计算局部骨骼精修增量 (帧 {frame_start}~{frame_end})...")
        msgs = build_refine_messages(
            user_prompt=user_prompt,
            scene_context=scene_context,
            body_mask=body_mask,
            fade_frames=fade_frames,
            history=history,
        )
        return request_animation_plan(config=config, messages=msgs, cancel_event=cancel_event)

    # Mode B: Simple / Multi-segment skeletal generation
    should_chunk = bool(auto_chunk_long_anim and total_span > max(32, int(chunk_frame_span)))

    if not should_chunk:
        if progress_cb:
            progress_cb(f"正在调用 {config.model} 生成关键帧 (帧 {frame_start}~{frame_end})...")
        msgs = build_messages(
            user_prompt=user_prompt,
            scene_context=scene_context,
            apply_mode=apply_mode,
            default_transform_mode=default_transform_mode,
            history=history,
        )
        try:
            return request_animation_plan(config=config, messages=msgs, cancel_event=cancel_event)
        except LLMClientError:
            if (cancel_event and cancel_event.is_set()) or not auto_chunk_long_anim or total_span < 30:
                raise
            # Self-healing fallback: even a short-range ultra-complex prompt falls back to 2 segments!
            if progress_cb:
                progress_cb("单次生成较复杂，自动切换为 2 段无缝续写模式...")
            should_chunk = True
            chunk_frame_span = max(24, total_span // 2)

    # Multi-segment seamless long-animation pipeline!
    if progress_cb:
        progress_cb(f"长动画自动分段：正在规划 {frame_start}~{frame_end} 帧分镜节奏...")

    total_usage: Dict[str, Any] = {}
    all_warnings: List[str] = []

    overall_summary, segments, beat_usage = _plan_long_animation_beats(
        config=config,
        user_prompt=user_prompt,
        scene_context=scene_context,
        frame_start=frame_start,
        frame_end=frame_end,
        max_segment_frames=max(24, int(chunk_frame_span)),
        cancel_event=cancel_event,
    )
    _accumulate_usage(total_usage, beat_usage)

    segment_plans: List[Dict[str, Any]] = []
    carry_pose: Optional[Dict[str, Any]] = None
    model_used = config.model
    n_segs = len(segments)

    # For multi-segment continuity, default to DELTA unless user explicitly forced ABSOLUTE
    seg_mode = "ABSOLUTE" if default_transform_mode == "ABSOLUTE" else "DELTA"

    for idx, seg in enumerate(segments):
        if cancel_event and cancel_event.is_set():
            raise LLMClientError("请求已取消。")

        s = int(seg["frame_start"])
        e = int(seg["frame_end"])
        title = seg.get("title") or f"第 {idx + 1} 段"
        desc = seg.get("description") or user_prompt
        next_prev = (
            f"{segments[idx + 1].get('title', '')}: {segments[idx + 1].get('description', '')[:120]}"
            if idx + 1 < n_segs
            else ""
        )

        if progress_cb:
            progress_cb(f"分段生成 [{idx + 1}/{n_segs}] {title} (帧 {s}~{e})...")

        plans_out, carry_pose, warns, seg_u, m_used = _generate_segment_with_autosplit(
            config=config,
            full_user_prompt=user_prompt,
            seg_idx=idx,
            total_segs=n_segs,
            seg_start=s,
            seg_end=e,
            seg_title=title,
            seg_desc=desc,
            next_preview=next_prev,
            scene_context=scene_context,
            default_transform_mode=seg_mode,
            previous_end_pose=carry_pose,
            cancel_event=cancel_event,
            progress_cb=progress_cb,
        )
        segment_plans.extend(plans_out)
        all_warnings.extend(warns)
        _accumulate_usage(total_usage, seg_u)
        if m_used:
            model_used = m_used

    merged_plan = merge_segment_plans(
        segment_plans=segment_plans,
        overall_summary=overall_summary,
        frame_start=frame_start,
        frame_end=frame_end,
        fps=sc.get("fps", 24),
    )

    elapsed = round(time.monotonic() - t0, 2)
    return LLMResult(
        plan=merged_plan,
        raw_content=json.dumps(merged_plan, ensure_ascii=False, indent=2),
        warnings=all_warnings,
        usage=total_usage,
        elapsed_sec=elapsed,
        model_used=model_used,
        segments_generated=len(segment_plans),
    )


def test_llm_connection(config: LLMConfig) -> Tuple[bool, str]:
    """Send a tiny chat completion request to verify Base URL, API Key, and Model ID."""
    test_cfg = LLMConfig(
        base_url=config.base_url,
        api_key=config.api_key,
        model=config.model,
        timeout=min(config.timeout, 30.0),
        temperature=0.0,
        max_tokens=64,
        use_json_mode=False,
        reasoning_effort="NONE",
        extra_headers=dict(config.extra_headers),
    )
    t0 = time.monotonic()
    try:
        content, _, model_used, _ = call_chat_completion(
            config=test_cfg,
            messages=[{"role": "user", "content": "Reply with OK only."}],
        )
        dt = round(time.monotonic() - t0, 2)
        snippet = content.strip().replace("\n", " ")[:40]
        return True, f"连接成功！模型: {model_used}，耗时 {dt}s，回复: {snippet}"
    except LLMClientError as exc:
        return False, str(exc)
    except Exception as exc:
        return False, f"连接异常：{exc}"


class AsyncGenerationTask:
    """Thread-safe background task holder polled by `bpy.app.timers` on the main thread."""

    def __init__(
        self,
        config: LLMConfig,
        user_prompt: str,
        scene_context: Dict[str, Any],
        metadata: Dict[str, Any],
        history: Optional[List[Dict[str, str]]] = None,
    ):
        self.config = config
        self.user_prompt = user_prompt
        self.scene_context = scene_context
        self.metadata = metadata
        self.history = history
        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self.started_at = time.monotonic()
        self.done = False
        self.progress_message = f"正在连接 {config.model} ..."
        self.result: Optional[LLMResult] = None
        self.error: Optional[str] = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self.cancel_event.set()

    @property
    def elapsed(self) -> float:
        return round(time.monotonic() - self.started_at, 1)

    def _set_progress(self, msg: str) -> None:
        with self._lock:
            self.progress_message = msg

    def _run(self) -> None:
        try:
            res = request_smart_animation_plan(
                config=self.config,
                user_prompt=self.user_prompt,
                scene_context=self.scene_context,
                apply_mode=self.metadata.get("apply_mode", "OVERWRITE_RANGE"),
                default_transform_mode=self.metadata.get("transform_mode", "AUTO"),
                history=self.history,
                auto_chunk_long_anim=bool(self.metadata.get("auto_chunk_long_anim", True)),
                chunk_frame_span=int(self.metadata.get("chunk_frame_span", 96)),
                cancel_event=self.cancel_event,
                progress_cb=self._set_progress,
                task_mode=str(self.metadata.get("task_mode", "GENERATE_SIMPLE")),
                body_mask=str(self.metadata.get("body_mask", "AUTO")),
                fade_frames=int(self.metadata.get("fade_frames", 8)),
            )
            with self._lock:
                self.result = res
                self.done = True
        except Exception as exc:
            with self._lock:
                self.error = str(exc)
                self.done = True

    def snapshot(self) -> Tuple[bool, Optional[LLMResult], Optional[str], str]:
        with self._lock:
            return self.done, self.result, self.error, self.progress_message

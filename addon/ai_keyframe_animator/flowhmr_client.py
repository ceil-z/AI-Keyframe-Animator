"""Zero-dependency Streamable HTTP MCP Client for local FlowHMR Desktop (v0.3.6+).

Connects directly from Blender to FlowHMR's local Streamable HTTP MCP endpoint
(`http://127.0.0.1:60551/mcp`) using only Python stdlib (`urllib.request`, `json`,
`threading`). Always bypasses system/Clash proxies for loopback connections so
local MCP calls never stall on external VPN/proxy nodes.

Supports the complete video-to-seamless-stitch workflow inside Blender:
1. Check FlowHMR backend status (`flowhmr_get_status`) — reports XPU/CUDA/CPU backend.
2. Browse FlowHMR job history (`flowhmr_list_jobs`) and 1-click export completed jobs.
3. Submit any local video file (`flowhmr_import_video`) with strict contract parameters,
   poll live progress (`flowhmr_get_job`), auto-handle person selection (`flowhmr_select_people`)
   and scene alignment (`flowhmr_prepare_scene`), cancel cleanly (`flowhmr_cancel_job`),
   and export a clean skeleton-only Mixamo/FlowHMR FBX (`flowhmr_export_motion` + `flowhmr_get_export`)
   ready to be appended and C2-stitched alongside HY-Motion / Mixamo clips!
"""

from __future__ import annotations

import base64
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .compat import is_local_url


class FlowHMRClientError(Exception):
    """Raised when FlowHMR MCP communication, job execution, or export fails."""


@dataclass
class FlowHMRConfig:
    mcp_url: str = "http://127.0.0.1:60551/mcp"
    auth_token: str = ""
    export_dir: str = ""
    fbx_profile: str = "mixamo"  # "mixamo" | "flowhmr"
    timeout: float = 30.0


@dataclass
class FlowHMRCandidateInfo:
    index: int
    start: int = 0
    end: int = 0
    num_frames: int = 0
    thumbnail_uri: str = ""
    thumbnail_path: str = ""


@dataclass
class FlowHMRActorExport:
    person_id: int
    filepath: str
    clip_name: str
    size_kb: float = 0.0


@dataclass
class FlowHMRVideoParams:
    steps: int = 20
    cfg_scale: float = 1.0
    static_camera: bool = True
    postprocess: bool = True
    correction_preset: str = "strong"  # "strong" | "normal"
    hamer: bool = False
    start_frame: int = 0
    end_frame: Optional[int] = None
    selection_policy: str = "automatic"  # "automatic" | "explicit"

    def to_mcp_params(self) -> Dict[str, Any]:
        """Build strict Pydantic-compatible `params` dict for `flowhmr_import_video`."""
        d: Dict[str, Any] = {
            "steps": max(1, min(100, int(self.steps))),
            "cfg_scale": max(0.0, min(10.0, float(self.cfg_scale))),
            "static_camera": bool(self.static_camera),
            "postprocess": bool(self.postprocess),
            "correction_preset": "normal" if self.correction_preset == "normal" else "strong",
            "hamer": bool(self.hamer),
            "start_frame": max(0, int(self.start_frame)),
        }
        if self.end_frame is not None and int(self.end_frame) >= d["start_frame"]:
            d["end_frame"] = int(self.end_frame)
        return d


@dataclass
class FlowHMRJobSummary:
    job_id: str
    status: str
    video_name: str = ""
    person_ids: List[int] = field(default_factory=list)
    has_fbx: bool = False
    scene_needs_build: bool = False
    progress: float = 0.0
    created: str = ""
    error: str = ""


@dataclass
class FlowHMRPipelineResult:
    job_id: str
    filepath: str
    clip_name: str
    elapsed_sec: float = 0.0
    size_kb: float = 0.0
    export_dir: str = ""
    warnings: List[str] = field(default_factory=list)
    actor_exports: List[FlowHMRActorExport] = field(default_factory=list)


def normalize_mcp_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if not u:
        u = "http://127.0.0.1:60551/mcp"
    if not (u.startswith("http://") or u.startswith("https://")):
        u = "http://" + u
    if not u.endswith("/mcp"):
        u = u + "/mcp"
    return u


def resolve_flowhmr_export_dir(configured_dir: str = "") -> Path:
    if configured_dir and configured_dir.strip():
        p = Path(configured_dir.strip())
    else:
        p = Path.home() / "Documents" / "AI_Motion_Library" / "flowhmr_exports"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _slugify(text: str, max_len: int = 32) -> str:
    s = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+", "_", (text or "").strip()).strip("_")
    return (s or "clip")[:max_len]


def _extract_mcp_tool_payload(rpc_obj: Dict[str, Any]) -> Dict[str, Any]:
    """Decode FastMCP Streamable HTTP JSON-RPC 2.0 `tools/call` response into a Python dict."""
    if not isinstance(rpc_obj, dict):
        raise FlowHMRClientError(f"FlowHMR MCP 返回了非 JSON 对象响应：{str(rpc_obj)[:200]}")

    if "error" in rpc_obj and rpc_obj["error"] is not None:
        err = rpc_obj["error"]
        if isinstance(err, dict):
            msg = err.get("message") or str(err)
            code = err.get("code")
            raise FlowHMRClientError(f"FlowHMR MCP 错误 ({code})：{msg}")
        raise FlowHMRClientError(f"FlowHMR MCP 错误：{err}")

    result = rpc_obj.get("result")
    if not isinstance(result, dict):
        raise FlowHMRClientError(f"FlowHMR MCP 响应缺少 result 字段：{str(rpc_obj)[:200]}")

    is_err = bool(result.get("isError"))
    # Prefer structuredContent when available (FastMCP >= 1.x returns structuredContent + content text)
    structured = result.get("structuredContent")
    text_chunks: List[str] = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            text_chunks.append(str(item.get("text") or ""))
    joined_text = "\n".join(text_chunks).strip()

    if is_err:
        # FlowHMR wraps structured errors as JSON: {"code": ..., "message": ..., "details": ...}
        try:
            err_json = json.loads(joined_text)
            if isinstance(err_json, dict) and "message" in err_json:
                code = err_json.get("code", "error")
                msg = err_json.get("message", joined_text)
                raise FlowHMRClientError(f"FlowHMR 返回错误 [{code}]：{msg}")
        except FlowHMRClientError:
            raise
        except Exception:
            pass
        raise FlowHMRClientError(f"FlowHMR 工具执行失败：{joined_text or str(result)[:300]}")

    if isinstance(structured, dict):
        # FastMCP RootModel wraps dict either directly or under "result"
        if len(structured) == 1 and "result" in structured and isinstance(structured["result"], dict):
            return structured["result"]
        return structured

    if joined_text:
        try:
            parsed = json.loads(joined_text)
            if isinstance(parsed, dict):
                return parsed
            return {"value": parsed}
        except json.JSONDecodeError:
            return {"text": joined_text}

    return result


def _parse_mcp_http_response(raw_bytes: bytes, content_type: str = "") -> Dict[str, Any]:
    """Parse either `application/json` or `text/event-stream` Streamable HTTP response body."""
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not text:
        raise FlowHMRClientError("FlowHMR MCP 返回了空响应。")

    if "text/event-stream" in (content_type or "").lower() or text.startswith("event:") or text.startswith("data:"):
        last_json: Optional[Dict[str, Any]] = None
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                payload_str = line[5:].strip()
                if payload_str:
                    try:
                        obj = json.loads(payload_str)
                        if isinstance(obj, dict):
                            last_json = obj
                    except json.JSONDecodeError:
                        pass
        if last_json is not None:
            return last_json
        raise FlowHMRClientError(f"无法解析 FlowHMR SSE 响应：{text[:240]}")

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise FlowHMRClientError(f"FlowHMR MCP 返回了无效 JSON：{text[:240]}") from exc


class FlowHMRClient:
    """Stateless Streamable HTTP MCP client tailored to FlowHMR Desktop."""

    def __init__(self, config: FlowHMRConfig) -> None:
        self.config = config
        self.url = normalize_mcp_url(config.mcp_url)
        self._req_id = 0
        self._lock = threading.Lock()

    def _next_id(self) -> int:
        with self._lock:
            self._req_id += 1
            return self._req_id

    def _headers(self) -> Dict[str, str]:
        hdrs = {
            "Content-Type": "application/json",
            # FastMCP Streamable HTTP requires both MIME types in Accept header
            "Accept": "application/json, text/event-stream",
            "User-Agent": "Blender-AI-Keyframe-Animator/2.2",
            "Connection": "close",
        }
        tok = (self.config.auth_token or "").strip()
        if tok:
            hdrs["Authorization"] = tok if tok.lower().startswith("bearer ") else f"Bearer {tok}"
        return hdrs

    def _post_rpc(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
        }
        if params is not None:
            payload["params"] = params

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, headers=self._headers(), method="POST")
        tout = float(timeout or self.config.timeout or 30.0)

        # Always bypass system/Clash proxy for loopback MCP requests!
        use_direct = is_local_url(self.url)
        try:
            if use_direct and getattr(urllib.request.urlopen, "__module__", "") == "urllib.request":
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                resp_cm = opener.open(req, timeout=tout)
            else:
                resp_cm = urllib.request.urlopen(req, timeout=tout)
            with resp_cm as resp:
                raw = resp.read()
                ctype = ""
                if hasattr(resp, "headers") and resp.headers:
                    ctype = str(resp.headers.get("Content-Type", ""))
                return _parse_mcp_http_response(raw, ctype)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            if exc.code == 401:
                raise FlowHMRClientError(
                    "FlowHMR MCP 认证失败 (HTTP 401)：FlowHMR 已开启访问令牌，请在插件的 FlowHMR 设置中填入正确的 MCP 访问令牌。"
                ) from exc
            if exc.code == 403:
                raise FlowHMRClientError(
                    f"FlowHMR MCP 拒绝访问 (HTTP 403)：请确认 MCP 地址为本机 `http://127.0.0.1:60551/mcp`。详情: {err_body}"
                ) from exc
            raise FlowHMRClientError(f"FlowHMR MCP HTTP {exc.code} 错误：{err_body or exc.reason}") from exc
        except (urllib.error.URLError, ConnectionRefusedError, OSError) as exc:
            err_s = str(exc)
            if "10061" in err_s or "refused" in err_s.lower() or "积极拒绝" in err_s:
                raise FlowHMRClientError(
                    f"未连接到本机 FlowHMR MCP 服务（{self.url}）。\n"
                    "请先启动 FlowHMR.exe → 点击窗口顶栏「MCP」→ 点击「启动服务」（推荐顺手勾选「自动开启 MCP」）。"
                ) from exc
            raise FlowHMRClientError(f"连接 FlowHMR MCP 失败（{self.url}）：{exc}") from exc

    def call_tool(
        self,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        rpc = self._post_rpc(
            "tools/call",
            {"name": tool_name, "arguments": arguments or {}},
            timeout=timeout,
        )
        return _extract_mcp_tool_payload(rpc)

    def get_status(self) -> Dict[str, Any]:
        return self.call_tool("flowhmr_get_status", {}, timeout=15.0)

    def test_connection(self) -> Tuple[bool, str]:
        try:
            st = self.get_status()
            dev = st.get("device_backend") or st.get("device") or "unknown"
            rt = st.get("runtime") or ""
            loaded = "模型已加载" if st.get("models_loaded") else "后端就绪(按需加载模型)"
            return True, f"FlowHMR MCP 连接成功！硬件后端: {dev} {f'({rt})' if rt else ''} · {loaded}"
        except Exception as exc:
            return False, str(exc)

    def list_jobs(self, limit: int = 20) -> List[FlowHMRJobSummary]:
        res = self.call_tool("flowhmr_list_jobs", {"limit": max(1, min(100, int(limit)))}, timeout=20.0)
        jobs_raw = res.get("jobs") or []
        out: List[FlowHMRJobSummary] = []
        for j in jobs_raw:
            if not isinstance(j, dict):
                continue
            jid = str(j.get("id") or j.get("job_id") or "")
            if not jid:
                continue
            vname = str(
                j.get("video_name")
                or j.get("filename")
                or j.get("original_filename")
                or j.get("name")
                or jid
            )
            pids = [int(p) for p in (j.get("person_ids") or []) if isinstance(p, int)]
            out.append(
                FlowHMRJobSummary(
                    job_id=jid,
                    status=str(j.get("status") or "unknown"),
                    video_name=vname,
                    person_ids=pids,
                    has_fbx=bool(j.get("has_fbx", False)),
                    scene_needs_build=bool(j.get("scene_needs_build", False)),
                    progress=float(j.get("progress") or 0.0),
                    created=str(j.get("created") or ""),
                    error=str(j.get("error") or ""),
                )
            )
        return out

    def import_video(
        self,
        video_path: str,
        params: Optional[FlowHMRVideoParams] = None,
    ) -> Dict[str, Any]:
        vp = Path(video_path).resolve()
        if not vp.is_file():
            raise FlowHMRClientError(f"视频文件不存在：{video_path}")
        if vp.suffix.lower() not in {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}:
            raise FlowHMRClientError(f"FlowHMR 不支持的视频格式：{vp.suffix}（支持 mp4/mov/avi/mkv/webm/m4v）")

        args: Dict[str, Any] = {
            "video_path": str(vp),
            "selection_policy": params.selection_policy if params else "automatic",
        }
        if params is not None:
            args["params"] = params.to_mcp_params()
        # Video upload to local backend can take a few seconds for large videos
        return self.call_tool("flowhmr_import_video", args, timeout=120.0)

    def get_job(self, job_id: str) -> Dict[str, Any]:
        return self.call_tool("flowhmr_get_job", {"job_id": job_id}, timeout=20.0)

    def select_people(self, job_id: str, candidate_indices: List[int]) -> Dict[str, Any]:
        return self.call_tool(
            "flowhmr_select_people",
            {"job_id": job_id, "candidate_indices": [int(i) for i in candidate_indices]},
            timeout=20.0,
        )

    def prepare_scene(self, job_id: str) -> Dict[str, Any]:
        return self.call_tool("flowhmr_prepare_scene", {"job_id": job_id}, timeout=20.0)

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        return self.call_tool("flowhmr_cancel_job", {"job_id": job_id}, timeout=15.0)

    def export_motion(
        self,
        job_id: str,
        output_path: str,
        fbx_profile: str = "mixamo",
        person_ids: Optional[List[int]] = None,
        overwrite: bool = True,
    ) -> Dict[str, Any]:
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        prof = fbx_profile if fbx_profile in {"flowhmr", "mixamo"} else "mixamo"
        options: Dict[str, Any] = {
            "job_id": str(job_id),
            "format": "fbx",
            "output_path": str(out_p),
            "overwrite": bool(overwrite),
            "fbx_profile": prof,
            "include_mesh": False,  # Skeleton-only FBX: tiny, blazing fast import & clean retargeting!
            "reference_pose": "none",
        }
        if person_ids:
            options["person_ids"] = [int(p) for p in person_ids]
        return self.call_tool("flowhmr_export_motion", {"options": options}, timeout=60.0)

    def get_export(self, export_id: str) -> Dict[str, Any]:
        return self.call_tool("flowhmr_get_export", {"export_id": export_id}, timeout=20.0)

    def read_resource_bytes(self, uri: str, timeout: float = 15.0) -> bytes:
        """Read a binary MCP resource (such as `flowhmr://jobs/{job_id}/people/{idx}` JPEG thumbnail)."""
        rpc = self._post_rpc("resources/read", {"uri": uri}, timeout=timeout)
        if "error" in rpc and rpc["error"] is not None:
            raise FlowHMRClientError(f"读取 FlowHMR 缩略图资源失败：{rpc['error']}")
        res = rpc.get("result") or {}
        contents = res.get("contents") or []
        for entry in contents:
            if not isinstance(entry, dict):
                continue
            blob = entry.get("blob")
            if isinstance(blob, str) and blob:
                return base64.b64decode(blob)
        raise FlowHMRClientError(f"FlowHMR 资源 `{uri}` 未返回有效图像数据。")

    def fetch_candidate_thumbnail(self, job_id: str, index: int, thumbnail_uri: str = "") -> str:
        """Download a candidate JPEG thumbnail from FlowHMR MCP into a local temp cache file."""
        uri = thumbnail_uri or f"flowhmr://jobs/{job_id}/people/{index}"
        raw = self.read_resource_bytes(uri)
        thumb_dir = Path(tempfile.gettempdir()) / "ai_anim_flowhmr_thumbs"
        thumb_dir.mkdir(parents=True, exist_ok=True)
        out = thumb_dir / f"{_slugify(job_id, 40)}_person_{index}.jpg"
        out.write_bytes(raw)
        return str(out.resolve())


def _poll_export_to_done(
    client: FlowHMRClient,
    job_id: str,
    clip_label: str,
    export_dir: Path,
    fbx_profile: str,
    person_ids: Optional[List[int]],
    cancel_event: threading.Event,
    progress_cb: Callable[[str], None],
    filename_suffix: str = "",
) -> Path:
    """Submit `flowhmr_export_motion` and poll `flowhmr_get_export` until the FBX file is published."""
    slug = _slugify(clip_label or job_id)
    sfx = f"_{filename_suffix}" if filename_suffix else ""
    out_file = export_dir / f"flowhmr_{slug}_{job_id[:8]}{sfx}_{fbx_profile}.fbx"
    progress_cb(f"正在导出 {fbx_profile.upper()} 骨架 FBX{sfx}...")
    sub = client.export_motion(
        job_id=job_id,
        output_path=str(out_file),
        fbx_profile=fbx_profile,
        person_ids=person_ids,
        overwrite=True,
    )
    export_id = str(sub.get("export_id") or "")
    if not export_id:
        raise FlowHMRClientError(f"FlowHMR 未返回有效的 export_id：{sub}")

    while True:
        if cancel_event.is_set():
            raise FlowHMRClientError("用户已取消导出。")
        info = client.get_export(export_id)
        st = str(info.get("status") or "")
        if st == "done":
            final_path = Path(str(info.get("path") or out_file))
            if not final_path.exists():
                raise FlowHMRClientError(f"导出已完成但文件不存在：{final_path}")
            return final_path
        if st == "failed":
            err = info.get("error")
            msg = err.get("message") if isinstance(err, dict) else str(err or "未知导出错误")
            raise FlowHMRClientError(f"FlowHMR FBX 导出失败：{msg}")
        progress_cb(f"FlowHMR 正在生成 FBX{sfx}（状态: {st or 'running'}）...")
        if cancel_event.wait(0.8):
            raise FlowHMRClientError("用户已取消导出。")


class AsyncFlowHMRTask:
    """Background worker supporting single-person & multi-person FlowHMR MCP workflows:
    - mode="VIDEO": Upload video -> poll progress -> interactive or auto person selection
      -> auto scene alignment for multi-person -> export 1 FBX per selected person!
    - mode="EXPORT_JOB": Export an existing completed single- or multi-person FlowHMR job_id!
    """

    def __init__(
        self,
        config: FlowHMRConfig,
        mode: str = "VIDEO",
        video_path: str = "",
        video_params: Optional[FlowHMRVideoParams] = None,
        existing_job_id: str = "",
        clip_label: str = "",
        auto_select_first_person: bool = True,
        export_all_people: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.config = config
        self.mode = mode
        self.video_path = video_path
        self.video_params = video_params or FlowHMRVideoParams()
        self.existing_job_id = existing_job_id
        self.clip_label = clip_label
        self.auto_select_first_person = auto_select_first_person
        self.export_all_people = export_all_people
        self.metadata = metadata or {}

        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self.done: bool = False
        self.result: Optional[FlowHMRPipelineResult] = None
        self.error: Optional[str] = None
        self.progress_message: str = "正在连接本机 FlowHMR MCP..."
        self.active_job_id: str = existing_job_id
        # Interactive candidate selection state when status == "waiting_user"
        self.waiting_for_selection: bool = False
        self.waiting_candidates: List[FlowHMRCandidateInfo] = []
        self._selection_submitted_indices: Optional[List[int]] = None
        self._selection_event = threading.Event()

        self.started_at: float = time.time()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def submit_person_selection(self, candidate_indices: List[int]) -> None:
        """Called from Blender UI when the user picks 1 or more candidates in explicit mode."""
        cleaned = sorted({int(i) for i in candidate_indices if int(i) >= 0})
        if not cleaned:
            return
        with self._lock:
            self._selection_submitted_indices = cleaned
            self.waiting_for_selection = False
            self.progress_message = f"已提交选人 {cleaned} 给 FlowHMR，继续动捕推理..."
        self._selection_event.set()

    def cancel(self) -> None:
        self.cancel_event.set()
        self._selection_event.set()
        # Best-effort cancellation of running FlowHMR GPU job so hardware is freed immediately
        jid = self.active_job_id
        if jid and self.mode == "VIDEO":
            try:
                FlowHMRClient(self.config).cancel_job(jid)
            except Exception:
                pass

    @property
    def elapsed(self) -> float:
        return round(time.time() - self.started_at, 1)

    def _set_progress(self, msg: str) -> None:
        with self._lock:
            self.progress_message = msg

    def snapshot(self) -> Tuple[bool, Optional[FlowHMRPipelineResult], Optional[str], str]:
        with self._lock:
            return self.done, self.result, self.error, self.progress_message

    def waiting_snapshot(self) -> Tuple[bool, str, List[FlowHMRCandidateInfo]]:
        with self._lock:
            return self.waiting_for_selection, self.active_job_id, list(self.waiting_candidates)

    def _run(self) -> None:
        t0 = time.time()
        try:
            client = FlowHMRClient(self.config)
            export_dir = resolve_flowhmr_export_dir(self.config.export_dir)
            warnings: List[str] = []

            if self.mode == "EXPORT_JOB":
                job_id = self.existing_job_id.strip()
                if not job_id:
                    raise FlowHMRClientError("请先选择一个已完成的 FlowHMR 任务。")
                self._set_progress(f"正在检查 FlowHMR 任务 {job_id}...")
                job = client.get_job(job_id)
                if job.get("scene_needs_build"):
                    self._set_progress("多人任务需对齐 3D 场景，正在请求 FlowHMR 对齐...")
                    client.prepare_scene(job_id)
                    job = self._wait_job_done(client, job_id)
                elif job.get("status") != "done":
                    raise FlowHMRClientError(f"任务 `{job_id}` 当前状态为 `{job.get('status')}`，尚未完成。")
                label = self.clip_label or Path(str(job.get("video_name") or job_id)).stem
            else:
                vp = Path(self.video_path)
                label = self.clip_label or vp.stem
                self._set_progress(f"阶段 1/3：上传视频 `{vp.name}` 到本机 FlowHMR...")
                created = client.import_video(str(vp), params=self.video_params)
                job_id = str(created.get("job_id") or created.get("id") or "")
                if not job_id:
                    raise FlowHMRClientError(f"FlowHMR 未返回有效 job_id：{created}")
                self.active_job_id = job_id

                self._set_progress(f"阶段 2/3：FlowHMR 视频动捕推理中（任务 {job_id}）...")
                job = self._wait_job_done(client, job_id)

            if self.cancel_event.is_set():
                return

            person_ids = [int(p) for p in (job.get("person_ids") or []) if isinstance(p, int)]
            if not person_ids:
                person_ids = [0]

            actor_exports: List[FlowHMRActorExport] = []
            target_pids = person_ids if (self.export_all_people and len(person_ids) > 1) else [person_ids[0]]

            for idx, pid in enumerate(target_pids):
                if self.cancel_event.is_set():
                    return
                multi_tag = f"p{pid}" if len(target_pids) > 1 else ""
                self._set_progress(
                    f"阶段 3/3：导出人物 #{pid}（{idx + 1}/{len(target_pids)}）{self.config.fbx_profile.upper()} 骨架 FBX..."
                )
                fbx_path = _poll_export_to_done(
                    client=client,
                    job_id=job_id,
                    clip_label=label,
                    export_dir=export_dir,
                    fbx_profile=self.config.fbx_profile,
                    person_ids=[pid],
                    cancel_event=self.cancel_event,
                    progress_cb=self._set_progress,
                    filename_suffix=multi_tag,
                )
                cname = f"[FlowHMR-P{pid}] {label}" if len(target_pids) > 1 else f"[FlowHMR] {label}"
                actor_exports.append(
                    FlowHMRActorExport(
                        person_id=pid,
                        filepath=str(fbx_path.resolve()),
                        clip_name=cname,
                        size_kb=round(fbx_path.stat().st_size / 1024.0, 1),
                    )
                )

            primary = actor_exports[0]
            res = FlowHMRPipelineResult(
                job_id=job_id,
                filepath=primary.filepath,
                clip_name=primary.clip_name,
                elapsed_sec=round(time.time() - t0, 2),
                size_kb=round(sum(a.size_kb for a in actor_exports), 1),
                export_dir=str(export_dir.resolve()),
                warnings=warnings,
                actor_exports=actor_exports,
            )
            with self._lock:
                self.result = res
                self.done = True
        except Exception as exc:
            with self._lock:
                self.waiting_for_selection = False
                self.error = str(exc)
                self.done = True

    def _wait_job_done(self, client: FlowHMRClient, job_id: str) -> Dict[str, Any]:
        selected_once = False
        scene_requested = False
        fetched_thumbs = False
        while True:
            if self.cancel_event.is_set():
                raise FlowHMRClientError("用户已取消 FlowHMR 视频动捕任务。")

            # Check if Blender UI just submitted an explicit person selection!
            pending_sel: Optional[List[int]] = None
            with self._lock:
                if self._selection_submitted_indices is not None:
                    pending_sel = list(self._selection_submitted_indices)
                    self._selection_submitted_indices = None
            if pending_sel is not None:
                try:
                    client.select_people(job_id, pending_sel)
                    selected_once = True
                except FlowHMRClientError as exc:
                    # First GUI/Agent choice wins; ignore if user already clicked in FlowHMR Desktop
                    if "waiting" not in str(exc).lower():
                        self._set_progress(f"选人同步提示：{exc}")

            job = client.get_job(job_id)
            st = str(job.get("status") or "")
            stage = str(job.get("stage") or job.get("current_stage") or "")
            prog = job.get("progress")
            prog_txt = ""
            if isinstance(prog, (int, float)):
                pct = prog * 100.0 if 0.0 < prog <= 1.0 else float(prog)
                prog_txt = f" {pct:.0f}%"

            if st != "waiting_user":
                with self._lock:
                    if self.waiting_for_selection:
                        self.waiting_for_selection = False

            if st == "done":
                if job.get("scene_needs_build") and not scene_requested:
                    scene_requested = True
                    self._set_progress("多人动捕完成，正在请求 FlowHMR 对齐 3D 相对站位与时间轴...")
                    client.prepare_scene(job_id)
                else:
                    return job
            elif st == "waiting_user":
                cands_raw = job.get("candidates") or []
                if self.auto_select_first_person and not selected_once and len(cands_raw) > 0:
                    selected_once = True
                    self._set_progress(f"检测到 {len(cands_raw)} 名候选人物，已自动选择主角 [0] 继续动捕...")
                    client.select_people(job_id, [0])
                else:
                    if not fetched_thumbs and len(cands_raw) > 0:
                        fetched_thumbs = True
                        parsed_cands: List[FlowHMRCandidateInfo] = []
                        for c in cands_raw:
                            if not isinstance(c, dict):
                                continue
                            c_idx = int(c.get("index", len(parsed_cands)))
                            uri = str(c.get("thumbnail_uri") or f"flowhmr://jobs/{job_id}/people/{c_idx}")
                            thumb_path = ""
                            try:
                                thumb_path = client.fetch_candidate_thumbnail(job_id, c_idx, uri)
                            except Exception:
                                thumb_path = ""
                            parsed_cands.append(
                                FlowHMRCandidateInfo(
                                    index=c_idx,
                                    start=int(c.get("start", 0)),
                                    end=int(c.get("end", 0)),
                                    num_frames=int(c.get("num_frames", 0)),
                                    thumbnail_uri=uri,
                                    thumbnail_path=thumb_path,
                                )
                            )
                        with self._lock:
                            self.waiting_candidates = parsed_cands
                            self.waiting_for_selection = True
                    self._set_progress(
                        f"检测到 {len(cands_raw)} 位人物！请在下方勾选 1 人或多人后点“确认选人”（也可直接在 FlowHMR 窗口点选）"
                    )
                    # Wake up immediately when user clicks Confirm in Blender, or poll every 1.2s for FlowHMR GUI selection
                    self._selection_event.wait(1.2)
                    self._selection_event.clear()
                    continue
            elif st == "failed":
                err = job.get("error") or "FlowHMR 动捕推理失败"
                raise FlowHMRClientError(f"FlowHMR 任务 `{job_id}` 失败：{err}")
            elif st == "cancelled":
                raise FlowHMRClientError(f"FlowHMR 任务 `{job_id}` 已取消。")
            else:
                stage_part = f" [{stage}]" if stage else ""
                self._set_progress(f"阶段 2/3：FlowHMR 推理中（{st}{stage_part}{prog_txt}）...")

            if self.cancel_event.wait(1.5):
                raise FlowHMRClientError("用户已取消 FlowHMR 视频动捕任务。")

"""Apply reviewed setup profiles without requiring Blender or unlocking paid services."""
import os
from pathlib import Path
from .free_motion import FREE_BACKENDS
from .t2m_client import T2M_PROVIDER_PRESETS
BACKENDS=tuple(T2M_PROVIDER_PRESETS)

def apply_setup(p,d):
    if d.get("backend") not in BACKENDS:raise ValueError("安装配置缺失或不合法")
    # Preserve cloud LLM provider/model/key and HF token; only change motion backend.
    p.t2m_provider=d["backend"]
    if d["backend"] in FREE_BACKENDS:p.t2m_free_only=True
    # Never unlock cloud access as a side effect of selecting an installer profile.
    if d.get("base_url"):
        field={"HY_MOTION_LOCAL_BRIDGE":"t2m_bridge_url","HY_MOTION_COMFYUI":"t2m_comfy_url","HY_MOTION_CUSTOM":"t2m_custom_url","HY_MOTION_MODELSCOPE":"t2m_ms_url"}.get(d["backend"])
        if field:setattr(p,field,d["base_url"])
        p.t2m_base_url=d["base_url"]
    if d.get("model") in ("HY-Motion-1.0","HY-Motion-1.0-Lite"):
        if d["backend"]=="HY_MOTION_MODELSCOPE":p.t2m_ms_model=d["model"]
        else:p.t2m_local_model=d["model"]
    if d["backend"] in {"FREE_MDM","FREE_DIP"}:
        for key, field in (("cpu_python","t2m_cpu_python"),("cpu_repo","t2m_cpu_repo"),("cpu_mdm_model","t2m_cpu_mdm_model"),("cpu_dip_model","t2m_cpu_dip_model")):
            if d.get(key) and d[key]!=getattr(p,field,""):
                setattr(p,field,d[key])
                p.t2m_cpu_trusted=False
        # Profile files cannot grant trust to Python code or model weights.
    if os.name=="nt" and d.get("flow_exe") and Path(d["flow_exe"]).is_file():p.flowhmr_exe_path=d["flow_exe"]
    if not p.flowhmr_mcp_url:p.flowhmr_mcp_url="http://127.0.0.1:60551/mcp"
    if d.get("gguf"):p.t2m_gguf_name=d["gguf"]

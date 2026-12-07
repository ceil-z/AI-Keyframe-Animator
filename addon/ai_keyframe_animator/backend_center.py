"""Backend center for the managed Windows distribution."""
import os, json, subprocess, platform, sys, textwrap
from pathlib import Path
import bpy
from .preferences import get_addon_preferences

def managed_root():
    if sys.platform=="darwin":
        return Path.home()/"Library"/"Application Support"/"AIKeyframeAnimator"
    if os.name=="nt":
        return Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"AIKeyframeAnimator"
    return Path(os.environ.get("XDG_CONFIG_HOME",str(Path.home()/".config")))/"AIKeyframeAnimator"
ROOT=managed_root()
CONFIG=ROOT/"setup.json"
FLOW_URL="https://github.com/xiaoerofficial021-collab/FlowHMR-Windows"
UPSTREAM_URL="https://github.com/flowhmr/flowhmr"
HY_URL="https://github.com/Tencent-Hunyuan/HY-Motion-1.0"
COMFY_URL="https://github.com/jtydhr88/ComfyUI-HY-Motion1"
BACKENDS=("HY_MOTION_HF_OFFICIAL","HY_MOTION_LOCAL_BRIDGE","HY_MOTION_COMFYUI","HY_MOTION_CUSTOM")

def read_setup():
    if not CONFIG.is_file():return {}
    try:
        d=json.loads(CONFIG.read_text(encoding="utf-8-sig"))
        return d if isinstance(d,dict) else {}
    except Exception:return {}
def apply_setup(p,d):
    if d.get("backend") not in BACKENDS:raise ValueError("安装配置缺失或不合法")
    # Preserve cloud LLM provider/model/key and HF token; only change motion backend.
    p.t2m_provider=d["backend"]
    if d.get("base_url"):p.t2m_base_url=d["base_url"]
    if d.get("model") in ("HY-Motion-1.0","HY-Motion-1.0-Lite"):p.t2m_local_model=d["model"]
    if os.name=="nt" and d.get("flow_exe") and Path(d["flow_exe"]).is_file():p.flowhmr_exe_path=d["flow_exe"]
    if not p.flowhmr_mcp_url:p.flowhmr_mcp_url="http://127.0.0.1:60551/mcp"
    if d.get("gguf"):p.t2m_gguf_name=d["gguf"]

class AI_ANIM_OT_apply_setup(bpy.types.Operator):
    bl_idname="ai_anim.apply_setup";bl_label="应用安装向导配置"
    def execute(self,context):
        try:
            p=get_addon_preferences(context)
            if not p:raise ValueError("未找到插件偏好")
            apply_setup(p,read_setup())
            self.report({"INFO"},"已应用文生动作与 FlowHMR 配置；原 LLM 密钥不变。请保存偏好设置。")
            return {"FINISHED"}
        except Exception as e:self.report({"ERROR"},str(e));return {"CANCELLED"}

def launch_managed(setup):
    if os.name=="nt":
        path=ROOT/("Setup.ps1" if setup else "StartBackend.ps1")
        if not path.is_file():raise FileNotFoundError("请先运行 Windows 发行包 Setup.cmd")
        subprocess.Popen(["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(path)],
                         cwd=str(ROOT),creationflags=getattr(subprocess,"CREATE_NEW_CONSOLE",0))
    elif sys.platform=="darwin":
        path=ROOT/("Setup.command" if setup else "StartBackend.command")
        if not path.is_file():raise FileNotFoundError("请先运行 macOS 发行包 Setup.command")
        subprocess.Popen(["/usr/bin/open","-a","Terminal",str(path)],cwd=str(ROOT))
    else:
        raise RuntimeError("此平台请使用手动后端配置；当前未提供 Linux 自动安装器")

class AI_ANIM_OT_open_setup(bpy.types.Operator):
    bl_idname="ai_anim.open_setup";bl_label="打开安装 / 维护向导"
    def execute(self,context):
        try:
            launch_managed(True);return {"FINISHED"}
        except Exception as e:self.report({"ERROR"},str(e));return {"CANCELLED"}

class AI_ANIM_OT_start_motion_backend(bpy.types.Operator):
    bl_idname="ai_anim.start_motion_backend";bl_label="启动已安装的本地动作后端"
    def execute(self,context):
        d=read_setup();p=get_addon_preferences(context)
        try:
            if not p or p.t2m_provider not in ("HY_MOTION_LOCAL_BRIDGE","HY_MOTION_COMFYUI"):
                raise ValueError("当前不是受管理的本地后端")
            if d.get("backend")!=p.t2m_provider:
                raise ValueError("安装向导和当前后端不一致；请应用配置或手动启动")
            launch_managed(False)
            self.report({"INFO"},"已请求启动后端，请查看控制台并测试连接")
            return {"FINISHED"}
        except Exception as e:self.report({"ERROR"},str(e));return {"CANCELLED"}

class VIEW3D_PT_ai_backend_center(bpy.types.Panel):
    bl_idname="VIEW3D_PT_ai_backend_center"
    bl_label="0. 安装向导 / 后端中心"
    bl_space_type="VIEW_3D";bl_region_type="UI";bl_category="AI 动画"
    bl_order=0
    def draw(self,context):
        p=get_addon_preferences(context);l=self.layout;d=read_setup()
        l.label(text="跨平台预览版 4.1.0",icon="PREFERENCES")
        if not p:l.label(text="插件偏好不可用");return
        l.operator("ai_anim.open_setup",icon="SETTINGS")
        l.operator("ai_anim.apply_setup",icon="IMPORT")
        if d:
            l.label(text="安装配置："+str(d.get("profile",""))[:40])
            l.label(text="安装目录："+str(ROOT)[-48:])
        else:l.label(text="未读取到安装向导配置")
        l.separator()
        l.prop(p,"t2m_provider");l.prop(p,"t2m_base_url")
        if p.t2m_provider in ("HY_MOTION_LOCAL_BRIDGE","HY_MOTION_COMFYUI"):
            l.prop(p,"t2m_local_model");l.prop(p,"t2m_local_timeout")
            if p.t2m_provider=="HY_MOTION_COMFYUI":l.prop(p,"t2m_gguf_name")
            l.operator("ai_anim.start_motion_backend",icon="PLAY")
        else:l.prop(p,"t2m_auth_token")
        l.operator("ai_anim.test_t2m_connection",icon="PLUGIN")
        l.separator()
        if os.name=="nt":
            l.prop(p,"flowhmr_exe_path")
            row=l.row(align=True);row.operator("ai_anim.flowhmr_launch",icon="PLAY");row.operator("ai_anim.flowhmr_test",icon="PLUGIN")
            l.label(text="首次使用请在 FlowHMR 中启用 MCP")
        else:
            l.label(text="Mac/Linux：使用上游动捕网页或外部 FBX",icon="INFO")
            op=l.operator("wm.url_open",text="打开 FlowHMR 上游 / 在线演示",icon="URL");op.url=UPSTREAM_URL
            l.operator("ai_anim.add_clip_files",text="导入动捕文件到动作队列",icon="IMPORT")
            l.operator("ai_anim.flowhmr_test",text="测试已有兼容 MCP",icon="PLUGIN")
        l.prop(p,"flowhmr_mcp_url");l.prop(p,"flowhmr_mcp_token")
        l.operator("ai_anim.open_preferences",icon="PREFERENCES")
        for url,label in ((FLOW_URL,"FlowHMR Windows"),(UPSTREAM_URL,"FlowHMR 上游"),(HY_URL,"HY-Motion"),(COMFY_URL,"ComfyUI HY-Motion")):
            op=l.operator("wm.url_open",text=label,icon="URL");op.url=url
CLASSES=(AI_ANIM_OT_apply_setup,AI_ANIM_OT_open_setup,AI_ANIM_OT_start_motion_backend,VIEW3D_PT_ai_backend_center)
def register():
    for c in CLASSES:bpy.utils.register_class(c)
def unregister():
    for c in reversed(CLASSES):bpy.utils.unregister_class(c)

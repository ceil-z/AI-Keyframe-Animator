"""Addon Preferences for AI Keyframe Animator.

Stores API provider preset, Base URL, API Key, Model ID, and generation settings.
Uses `__package__` as `bl_idname` so preferences work identically for both
Blender 4.2+/5.0 Extensions and legacy Blender 3.6-4.1 add-ons.
"""


import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)

from .compat import check_online_access_allowed, is_local_url
from .free_motion import FREE_BACKENDS, MODEL_BACKENDS
from .flowhmr_client import FlowHMRConfig
from .llm_client import LLMConfig, resolve_api_key
from .presets import PROVIDER_PRESETS, get_provider_enum_items
from .t2m_client import (
    T2M_PROVIDER_PRESETS,
    LOCK_ALLOWED_BACKENDS,
    T2MConfig,
    get_t2m_provider_enum_items,
    resolve_t2m_token,
)


def _on_provider_update(self, _context) -> None:
    """Populate default Base URL and Model ID when switching provider preset."""
    preset = PROVIDER_PRESETS.get(self.provider)
    if not preset:
        return
    if self.provider != "CUSTOM":
        self.base_url = preset["base_url"]
        self.model_name = preset["default_model"]
        self.use_json_mode = bool(preset.get("supports_json_mode", True))


def _on_t2m_provider_update(self, _context) -> None:
    """Populate default HY-Motion Gradio URL when switching Text-to-Motion provider preset."""
    preset = T2M_PROVIDER_PRESETS.get(self.t2m_provider)
    if not preset:
        return
    # Keep legacy field for migration; new providers have independent URLs.
    if not self.is_property_set("t2m_base_url"):
        self.t2m_base_url = preset["base_url"]


def draw_t2m_settings(layout,prefs):
    layout.prop(prefs,"t2m_free_only",text="零云端费用锁定（文字动作）",icon="LOCKED" if prefs.t2m_free_only else "UNLOCKED")
    layout.prop(prefs,"t2m_provider",text="引擎")
    provider=prefs.t2m_provider
    if prefs.t2m_free_only and provider not in LOCK_ALLOWED_BACKENDS:
        layout.label(text="远程后端已锁定；确认费用后才可手动解锁。",icon="ERROR")
        return
    if not prefs.t2m_free_only and provider not in LOCK_ALLOWED_BACKENDS:
        layout.label(text="远程服务可能收费，先确认配额和计费。",icon="ERROR")
    if provider in FREE_BACKENDS:
        if provider in MODEL_BACKENDS:
            layout.label(text="仅本机模型；需先安装独立环境（实验性）。",icon="INFO")
            layout.prop(prefs,"t2m_cpu_python")
            layout.prop(prefs,"t2m_cpu_repo")
            layout.prop(prefs,"t2m_cpu_dip_model" if provider=="FREE_DIP" else "t2m_cpu_mdm_model")
            layout.prop(prefs,"t2m_cpu_trusted")
            layout.prop(prefs,"t2m_cpu_threads")
            layout.prop(prefs,"t2m_local_timeout")
            layout.prop(prefs,"t2m_cfg_scale",text="CFG")
            layout.label(text="英文提示词，每行一段；免导演 API。",icon="INFO")
            layout.label(text="单段 ≤9.8秒；DiP 至少2秒。",icon="INFO")
        else:
            layout.label(text="无需模型/Token。中文或英文基本动作。",icon="INFO")
            layout.label(text="例如：走路、转身、挥手、下蹲。",icon="INFO")
            layout.label(text="程序化模板，不是 AI 动捕。",icon="INFO")
        layout.prop(prefs,"t2m_cache_dir",text="保存库")
        layout.operator("ai_anim.test_t2m_connection",text="检查本地配置",icon="CHECKMARK").test_backup=False
        return
    if provider=="HY_MOTION_HF_OFFICIAL":
        layout.prop(prefs,"t2m_auth_token",text="本人 HF Token")
        layout.prop(prefs,"t2m_fallback_backend")
        layout.label(text="HF 免费 GPU 有配额；可配置独立魔搭/本地备用。",icon="INFO")
    elif provider=="HY_MOTION_CUSTOM":
        layout.prop(prefs,"t2m_custom_url",text="服务地址")
        layout.prop(prefs,"t2m_custom_token",text="服务 Token")
        layout.label(text="使用本人有授权的独立服务；费用依服务商。",icon="INFO")
    fallback=prefs.t2m_fallback_backend if provider=="HY_MOTION_HF_OFFICIAL" else "OFF"
    local_modes={provider,fallback}
    if "HY_MOTION_MODELSCOPE" in local_modes:
        layout.prop(prefs,"t2m_ms_url",text="魔搭运行地址")
        layout.prop(prefs,"t2m_ms_key",text="创空间访问密钥")
        layout.prop(prefs,"t2m_ms_model")
        layout.prop(prefs,"t2m_ms_timeout")
        layout.label(text="先部署配套创空间；不是魔搭账号 Token。",icon="INFO")
        layout.label(text="魔搭也有算力限制，可能产生云资源费用。",icon="INFO")
    if "HY_MOTION_LOCAL_BRIDGE" in local_modes:
        layout.prop(prefs,"t2m_bridge_url")
    if "HY_MOTION_COMFYUI" in local_modes:
        layout.prop(prefs,"t2m_comfy_url")
        layout.prop(prefs,"t2m_gguf_name")
    if local_modes & {"HY_MOTION_LOCAL_BRIDGE","HY_MOTION_COMFYUI"}:
        layout.prop(prefs,"t2m_local_model")
        layout.prop(prefs,"t2m_local_timeout")
        layout.label(text="需先安装模型并启动本机服务。",icon="INFO")
    if provider in {"HY_MOTION_HF_OFFICIAL","HY_MOTION_CUSTOM","HY_MOTION_MODELSCOPE"}:
        layout.prop(prefs,"t2m_proxy_url",text="代理")
    if prefs.t2m_free_only:
        layout.label(text="仅连接本机；英文直出，免导演 API。",icon="LOCKED")
        layout.label(text="请确认本机服务不转发至付费云端。",icon="INFO")
    else:
        layout.prop(prefs,"t2m_direct_english")
    layout.prop(prefs,"t2m_cfg_scale",text="CFG")
    layout.prop(prefs,"t2m_cache_dir",text="保存库")
    layout.operator("ai_anim.test_t2m_connection",text="测试当前后端",icon="PLUGIN").test_backup=False
    if fallback!="OFF":
        layout.operator("ai_anim.test_t2m_connection",text="测试备用后端",icon="PLUGIN").test_backup=True


class AIKeyframeAnimatorPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    provider: EnumProperty(
        name="模型服务商",
        description="选择模型 API 提供商预设，或使用自定义 OpenAI 兼容接口",
        items=get_provider_enum_items(),
        default="DEEPSEEK_OFFICIAL",
        update=_on_provider_update,
    )

    base_url: StringProperty(
        name="API Base URL",
        description="OpenAI 兼容接口根地址（例如 https://api.deepseek.com/v1）",
        default="https://api.deepseek.com/v1",
    )

    api_key: StringProperty(
        name="API Key",
        description="模型服务商 API Key（留空时会自动尝试读取环境变量如 DEEPSEEK_API_KEY / AI_ANIMATOR_API_KEY）",
        default="",
        subtype="PASSWORD",
    )

    model_name: StringProperty(
        name="模型名称 (Model ID)",
        description="请求的模型标识符，如 deepseek-flash（DeepSeek V4.1 Flash）、deepseek-chat 等",
        default="deepseek-flash",
    )

    reasoning_effort: EnumProperty(
        name="思考强度 (Reasoning)",
        description="针对 DeepSeek V4.1 Flash 等混合思考模型控制思考预算；“自动”会在 deepseek-flash 上使用低强度思考以避免挤占 JSON 输出预算",
        items=[
            ("AUTO", "自动 (推荐)", "对 deepseek-flash 自动采用 low 思考强度，其它模型按默认"),
            ("NONE", "关闭 (最快/最省Token)", "关闭隐式思考，100% Token 用于直接输出关键帧 JSON"),
            ("LOW", "低 (平衡推荐)", "轻量 3D 规划思考 + 快速输出稳定 JSON"),
            ("MEDIUM", "中 (复杂动作)", "更细致的动作编排思考（建议 max_tokens ≥ 16384）"),
            ("HIGH", "高 (深度思考)", "深度推理思考（较慢，建议 max_tokens ≥ 32768）"),
        ],
        default="AUTO",
    )

    temperature: FloatProperty(
        name="随机度 (Temperature)",
        description="较低的值动作更稳定严谨，较高的值动作更有创意变化",
        default=0.4,
        min=0.0,
        max=1.5,
        step=5,
        precision=2,
    )

    max_tokens: IntProperty(
        name="最大输出 Token",
        description="复杂多骨骼或带思考模式的动画需要充足的输出预算（建议 ≥ 16384）",
        default=16384,
        min=1024,
        max=65536,
    )

    timeout: FloatProperty(
        name="超时时间 (秒)",
        description="等待单次模型响应的最大秒数",
        default=180.0,
        min=10.0,
        max=600.0,
    )

    use_json_mode: BoolProperty(
        name="启用 JSON 严格模式",
        description="发送 response_format=json_object（若接口不支持会自动降级重试）",
        default=True,
    )

    max_bones_per_armature: IntProperty(
        name="单骨架最大识别骨骼数",
        description="在物体模式选中大型骨架时，最多提取的骨骼数量（姿态模式按实际选中骨骼提取）",
        default=80,
        min=1,
        max=300,
    )

    # ===== v2.1 HY-Motion 1.0 Cloud / Self-Hosted Text-to-Motion Settings =====
    t2m_provider: EnumProperty(
        name="文生动作引擎",
        description="选择程序化 CPU、MDM、DiP、本机 HY-Motion / ComfyUI、云端或独立 Gradio 服务",
        items=get_t2m_provider_enum_items(),
        default="FREE_PROCEDURAL",
        update=_on_t2m_provider_update,
    )

    t2m_free_only: BoolProperty(name="零云端费用锁定（文字动作）",default=True,description="阻止文字动作的远程后端和导演 API，允许本机 CPU/loopback 桥接；不控制独立服务内部行为、其他模块或已开启的云资源")
    t2m_cpu_python: StringProperty(name="独立 Python 可执行文件",subtype="FILE_PATH",default="")
    t2m_cpu_repo: StringProperty(name="MDM / DiP 仓库目录",subtype="DIR_PATH",default="")
    t2m_cpu_mdm_model: StringProperty(name="MDM 50步权重 (.pt)",subtype="FILE_PATH",default="")
    t2m_cpu_dip_model: StringProperty(name="DiP 10步权重 (.pt)",subtype="FILE_PATH",default="")
    t2m_cpu_trusted: BoolProperty(name="信任所选官方源码与权重",default=False,description="外部 Python 会执行该本机仓库，并加载官方 PyTorch checkpoint；仅使用可信来源")
    t2m_cpu_threads: IntProperty(name="CPU 线程",default=4,min=1,max=32)

    t2m_base_url: StringProperty(
        name="HY-Motion 服务地址",
        description="HY-Motion 1.0 Gradio 服务根地址（官方云端 https://tencent-hy-motion-1-0.hf.space 或自建地址）",
        default="https://tencent-hy-motion-1-0.hf.space",
    )

    t2m_auth_token: StringProperty(
        name="访问 Token (可选)",
        description="官方 Hugging Face 账号的 Token（账号仍有 GPU 配额）；可通过 HF_TOKEN 环境变量配置",
        default="",
        subtype="PASSWORD",
    )

    t2m_custom_token: StringProperty(name="独立服务 Token", default="", subtype="PASSWORD",
        description="只发送到自定义 Gradio 地址，不与 Hugging Face 共用")
    t2m_custom_url: StringProperty(name="独立服务地址",default="http://127.0.0.1:7860",
        description="自己或有授权的 HY-Motion Gradio 根地址")
    t2m_bridge_url: StringProperty(name="本地桥接地址",default="http://127.0.0.1:7861")
    t2m_comfy_url: StringProperty(name="本地 ComfyUI 地址",default="http://127.0.0.1:8188")
    t2m_local_model: EnumProperty(name="本地动作模型",items=[
        ("HY-Motion-1.0-Lite","Lite","轻量模型"),
        ("HY-Motion-1.0","Standard","标准模型")],default="HY-Motion-1.0-Lite")
    t2m_gguf_name: StringProperty(name="ComfyUI GGUF 文件名",default="Qwen3-8B-Q4_K_M.gguf")
    t2m_local_timeout: IntProperty(name="本地等待上限(秒)",default=3600,min=60,max=86400)
    t2m_ms_url: StringProperty(name="魔搭创空间运行地址",default="",
        description="部署后的 Gradio HTTPS 根地址，从创空间 API 页面复制；不是 modelscope.cn/studios 项目链接")
    t2m_ms_key: StringProperty(name="创空间独立访问密钥",default="",subtype="PASSWORD",
        description="对应创空间密文 AI_MOTION_ACCESS_KEY；不填写 HF、DeepSeek 或魔搭账号 Token")
    t2m_ms_model: EnumProperty(name="魔搭动作模型",items=[
        ("HY-Motion-1.0-Lite","Lite","轻量版，需足够云端显存"),
        ("HY-Motion-1.0","Standard","标准版，需足够云端显存")],default="HY-Motion-1.0-Lite")
    t2m_ms_timeout: IntProperty(name="魔搭等待上限(秒)",default=900,min=60,max=7200)
    t2m_fallback_backend: EnumProperty(name="云端额度不足时",items=[
        ("OFF","停止并提示","不会自动向其他服务提交"),
        ("HY_MOTION_LOCAL_BRIDGE","切换本地官方桥接","只在明确的配额不足时使用已配置本地服务"),
        ("HY_MOTION_COMFYUI","切换本地 ComfyUI","只在明确的配额不足时使用已配置本地服务"),
        ("HY_MOTION_MODELSCOPE","切换魔搭创空间","仅使用已配置且获授权的魔搭服务；算力费用与额度由部署者负责")],
        default="OFF")
    t2m_direct_english: BoolProperty(name="直接英文提示词（免导演 API）",default=False,
        description="不请求 DeepSeek；单段英文直接推理，长动作每行一个英文片段，使用设定时长")

    t2m_cfg_scale: FloatProperty(
        name="引导强度 (CFG)",
        description="HY-Motion 文本遵循强度（推荐 5.0；越高越贴合文本，过低更自由）",
        default=5.0,
        min=1.0,
        max=10.0,
        step=25,
        precision=1,
    )

    t2m_cache_dir: StringProperty(
        name="生成动作保存目录",
        description="生成的 .hymotion.json 动作片段自动永久缓存于此目录以便动作库反复拼接复用（留空默认 ~/Documents/AI_Motion_Library）",
        default="",
        subtype="DIR_PATH",
    )

    t2m_proxy_url: StringProperty(
        name="网络代理 (留空自动)",
        description="留空自动读取 Windows 系统代理并在 SSL 报错时自动切换直连与系统 Schannel 引擎；也可手填如 http://127.0.0.1:7892，或填 DIRECT 强制直连",
        default="",
    )

    # ===== v2.2 Local FlowHMR MCP Bridge Settings =====
    flowhmr_mcp_url: StringProperty(
        name="FlowHMR MCP 地址",
        description="本机 FlowHMR 桌面版开启 MCP 服务后的地址（默认 http://127.0.0.1:60551/mcp）",
        default="http://127.0.0.1:60551/mcp",
    )

    flowhmr_mcp_token: StringProperty(
        name="MCP 访问令牌 (可选)",
        description="仅当在 FlowHMR 顶栏 MCP 设置中开启了“启用访问令牌”时才需要填写",
        default="",
        subtype="PASSWORD",
    )

    flowhmr_exe_path: StringProperty(
        name="FlowHMR 程序路径",
        description="可选：指向本机 FlowHMR.exe，支持在 Blender 面板一键启动",
        default="",
        subtype="FILE_PATH",
    )

    flowhmr_fbx_profile: EnumProperty(
        name="导出骨骼预设",
        description="通过 MCP 自动导出 FBX 时的骨骼格式预设（灭霸/Mixamo 角色推荐 Mixamo 骨架）",
        items=[
            ("mixamo", "Mixamo 骨架 (推荐)", "导出 65 骨 Mixamo 通用纯骨架 FBX，与 Tripo/Mixamo 角色无缝匹配"),
            ("flowhmr", "FlowHMR 原生 SMPL-H", "导出 52 骨 SMPL-H 骨架 FBX"),
        ],
        default="mixamo",
    )

    flowhmr_export_dir: StringProperty(
        name="FlowHMR 导出目录",
        description="MCP 导出 FBX 保存目录（留空则自动存入生成动作库下的 flowhmr_exports 文件夹）",
        default="",
        subtype="DIR_PATH",
    )

    def build_llm_config(self) -> LLMConfig:
        """Build an `LLMConfig` from current preferences + env var fallback."""
        key = resolve_api_key(self.api_key, self.provider)
        return LLMConfig(
            base_url=self.base_url.strip(),
            api_key=key,
            model=self.model_name.strip(),
            timeout=float(self.timeout),
            temperature=float(self.temperature),
            max_tokens=int(self.max_tokens),
            use_json_mode=bool(self.use_json_mode),
            reasoning_effort=str(self.reasoning_effort),
        )

    def build_t2m_config(self, fallback_dir: str = "") -> T2MConfig:
        backend = self.t2m_provider
        if self.t2m_free_only and backend not in LOCK_ALLOWED_BACKENDS:
            raise ValueError("零云端费用锁定已开启。请选择本地 CPU、HY-Motion 或 ComfyUI；远程服务需手动解锁。")
        if backend in FREE_BACKENDS:
            def abs_path(v):return bpy.path.abspath(v).strip() if v.strip() else ""
            return T2MConfig(backend=backend,base_url="",auth_token="",free_only=True,
                cache_dir=abs_path(self.t2m_cache_dir) or abs_path(fallback_dir),cfg_scale=float(self.t2m_cfg_scale),
                timeout=float(self.t2m_local_timeout),fallback_backend="OFF",proxy_url="DIRECT",
                cpu_python=abs_path(self.t2m_cpu_python),cpu_repo=abs_path(self.t2m_cpu_repo),
                cpu_mdm_model=abs_path(self.t2m_cpu_mdm_model),cpu_dip_model=abs_path(self.t2m_cpu_dip_model),
                cpu_threads=int(self.t2m_cpu_threads),cpu_trusted=bool(self.t2m_cpu_trusted))
        if backend == "HY_MOTION_HF_OFFICIAL":
            base=T2M_PROVIDER_PRESETS[backend]["base_url"]
            token=resolve_t2m_token(self.t2m_auth_token,backend)
        elif backend == "HY_MOTION_MODELSCOPE":
            base=self.t2m_ms_url.strip()
            token=self.t2m_ms_key.strip()
        elif backend == "HY_MOTION_CUSTOM":
            # Preserve older address settings when possible. Custom auth is separate.
            base=self.t2m_custom_url.strip()
            if self.t2m_base_url.strip() and self.t2m_base_url.strip()!=T2M_PROVIDER_PRESETS["HY_MOTION_HF_OFFICIAL"]["base_url"]:
                old=self.t2m_base_url.strip()
                if old not in {T2M_PROVIDER_PRESETS["HY_MOTION_LOCAL_BRIDGE"]["base_url"],T2M_PROVIDER_PRESETS["HY_MOTION_COMFYUI"]["base_url"]}:
                    if not self.is_property_set("t2m_custom_url"):
                        self.t2m_custom_url=old
                        base=old
            token=resolve_t2m_token(self.t2m_custom_token,backend)
        else:
            field="t2m_bridge_url" if backend=="HY_MOTION_LOCAL_BRIDGE" else "t2m_comfy_url"
            base=getattr(self,field).strip()
            old=self.t2m_base_url.strip()
            if not self.is_property_set(field) and old:
                from .local_motion_backends import local_url, BackendError
                try:
                    candidate=local_url(old)
                    other="HY_MOTION_COMFYUI" if backend=="HY_MOTION_LOCAL_BRIDGE" else "HY_MOTION_LOCAL_BRIDGE"
                    if candidate != T2M_PROVIDER_PRESETS[other]["base_url"]:
                        base=candidate
                        setattr(self,field,base)
                except BackendError:
                    pass
            token=""
        fallback=self.t2m_fallback_backend if backend=="HY_MOTION_HF_OFFICIAL" and not self.t2m_free_only else "OFF"
        backup_url=self.t2m_bridge_url.strip() if fallback=="HY_MOTION_LOCAL_BRIDGE" else self.t2m_comfy_url.strip() if fallback=="HY_MOTION_COMFYUI" else ""
        if fallback=="HY_MOTION_MODELSCOPE":
            backup_url=self.t2m_ms_url.strip()
        cdir=bpy.path.abspath(self.t2m_cache_dir).strip() if self.t2m_cache_dir else ""
        if not cdir and fallback_dir:
            cdir=bpy.path.abspath(fallback_dir).strip()
        local_backend=backend in {"HY_MOTION_LOCAL_BRIDGE","HY_MOTION_COMFYUI"}
        return T2MConfig(base_url=base,auth_token=token,backend=backend,free_only=bool(self.t2m_free_only),
                         cfg_scale=float(self.t2m_cfg_scale),
                         timeout=float(self.t2m_ms_timeout) if backend=="HY_MOTION_MODELSCOPE" else float(self.t2m_local_timeout) if local_backend else max(180.0,float(self.timeout)),
                         cache_dir=cdir,local_model=self.t2m_ms_model if backend=="HY_MOTION_MODELSCOPE" else self.t2m_local_model,
                         gguf_name=self.t2m_gguf_name,
                         fallback_backend=fallback,fallback_url=backup_url,
                         fallback_timeout=float(self.t2m_ms_timeout) if fallback=="HY_MOTION_MODELSCOPE" else float(self.t2m_local_timeout),
                         fallback_auth_token=self.t2m_ms_key.strip() if fallback=="HY_MOTION_MODELSCOPE" else "",
                         fallback_model=self.t2m_ms_model if fallback=="HY_MOTION_MODELSCOPE" else "",
                         proxy_url="DIRECT" if local_backend else self.t2m_proxy_url.strip())

    def build_flowhmr_config(self, fallback_dir: str = "") -> FlowHMRConfig:
        """Build a `FlowHMRConfig` for local FlowHMR Streamable HTTP MCP."""
        edir = bpy.path.abspath(self.flowhmr_export_dir).strip() if self.flowhmr_export_dir else ""
        if not edir:
            t2m_dir = bpy.path.abspath(self.t2m_cache_dir).strip() if self.t2m_cache_dir else ""
            if t2m_dir:
                edir = t2m_dir
            elif fallback_dir:
                edir = bpy.path.abspath(fallback_dir).strip()
        return FlowHMRConfig(
            mcp_url=self.flowhmr_mcp_url.strip() or "http://127.0.0.1:60551/mcp",
            auth_token=self.flowhmr_mcp_token.strip(),
            export_dir=edir,
            fbx_profile=str(self.flowhmr_fbx_profile),
            timeout=30.0,
        )

    def draw(self, context) -> None:
        layout = self.layout

        # Online access reminder for Blender 4.2+
        allowed, reason = check_online_access_allowed(self.base_url)
        if not allowed:
            warn_box = layout.box()
            warn_box.alert = True
            warn_box.label(text="需要开启 Blender 在线访问权限才能调用远程模型 API", icon="ERROR")
            warn_box.label(text="路径: 偏好设置 → 系统 → 网络 → 勾选“允许在线访问”")

        box = layout.box()
        box.label(text="模型接口配置（OpenAI 兼容协议）", icon="WORLD")
        box.prop(self, "provider")
        box.prop(self, "base_url")
        box.prop(self, "api_key")

        resolved_key = resolve_api_key(self.api_key, self.provider)
        if not self.api_key and resolved_key:
            box.label(text="已自动检测到系统环境变量中的 API Key", icon="CHECKMARK")
        elif not resolved_key and not is_local_url(self.base_url):
            preset = PROVIDER_PRESETS.get(self.provider, {})
            env_hint = preset.get("env_var") or "AI_ANIMATOR_API_KEY"
            box.label(text=f"未填 API Key（也可设置环境变量 {env_hint}）", icon="INFO")

        box.prop(self, "model_name")

        # Quick model buttons for current provider
        preset = PROVIDER_PRESETS.get(self.provider, {})
        quick_models = preset.get("models", [])
        if quick_models:
            sub = box.box()
            sub.label(text="快捷切换推荐模型:", icon="PRESET")
            col = sub.column(align=True)
            for mid, label in quick_models:
                op = col.operator("ai_anim.select_preset_model", text=label, depress=(self.model_name == mid))
                op.model_id = mid

        row = box.row(align=True)
        row.scale_y = 1.25
        row.operator("ai_anim.test_connection", text="测试 API 连接", icon="PLUGIN")

        # HY-Motion 1.0 Text-to-Motion settings box
        t2m_box = layout.box()
        t2m_box.label(text="文字生成动作：多后端", icon="ARMATURE_DATA")
        draw_t2m_settings(t2m_box,self)

        # FlowHMR Local MCP settings box
        fh_box = layout.box()
        fh_box.label(text="本机 FlowHMR 视频动捕直连 (Streamable HTTP MCP)", icon="SEQUENCE")
        fh_box.prop(self, "flowhmr_mcp_url")
        fh_box.prop(self, "flowhmr_mcp_token")
        fh_row = fh_box.row(align=True)
        fh_row.prop(self, "flowhmr_fbx_profile")
        fh_row.prop(self, "flowhmr_export_dir")
        fh_box.prop(self, "flowhmr_exe_path")
        fh_btn = fh_box.row(align=True)
        fh_btn.scale_y = 1.2
        fh_btn.operator("ai_anim.flowhmr_test", text="测试 FlowHMR MCP 连接", icon="PLUGIN")
        fh_btn.operator("ai_anim.flowhmr_launch", text="启动 FlowHMR", icon="PLAY")

        adv = layout.box()
        adv.label(text="生成参数与性能限制", icon="PREFERENCES")
        adv.prop(self, "reasoning_effort")
        row1 = adv.row(align=True)
        row1.prop(self, "temperature")
        row1.prop(self, "max_tokens")
        row2 = adv.row(align=True)
        row2.prop(self, "timeout")
        row2.prop(self, "max_bones_per_armature")
        adv.prop(self, "use_json_mode")


def get_addon_preferences(context=None) -> AIKeyframeAnimatorPreferences | None:
    """Safely retrieve this addon's preferences across Extension and Legacy installations."""
    ctx = context or bpy.context
    prefs = getattr(ctx, "preferences", None)
    if not prefs:
        return None
    addon = prefs.addons.get(__package__)
    if addon is not None:
        return addon.preferences
    # Fallback search by package suffix if needed
    for name, entry in prefs.addons.items():
        if name.endswith("ai_keyframe_animator"):
            return entry.preferences
    return None

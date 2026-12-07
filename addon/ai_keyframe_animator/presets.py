"""Model provider presets and pure-skeletal prompt templates (v3.0)."""

from __future__ import annotations

from typing import Dict, List, Tuple


# Provider presets: id -> {label, base_url, default_model, models, env_var, requires_key, supports_json_mode}
PROVIDER_PRESETS: Dict[str, Dict] = {
    "DEEPSEEK_OFFICIAL": {
        "label": "DeepSeek 官方 (V4.1 Flash / Chat / Reasoner)",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-flash",
        "models": [
            ("deepseek-flash", "DeepSeek V4.1 Flash (deepseek-flash, 推荐/极省钱)"),
            ("deepseek-chat", "DeepSeek Chat (deepseek-chat)"),
            ("deepseek-reasoner", "DeepSeek Reasoner (deepseek-reasoner, 深度思考)"),
        ],
        "env_var": "DEEPSEEK_API_KEY",
        "requires_key": True,
        "supports_json_mode": True,
    },
    "SILICONFLOW": {
        "label": "硅基流动 SiliconFlow",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_model": "deepseek-ai/DeepSeek-V4.1-Flash",
        "models": [
            ("deepseek-ai/DeepSeek-V4.1-Flash", "DeepSeek-V4.1-Flash"),
            ("deepseek-ai/DeepSeek-V3", "DeepSeek-V3"),
            ("deepseek-ai/DeepSeek-R1", "DeepSeek-R1"),
            ("Qwen/Qwen2.5-72B-Instruct", "Qwen2.5-72B-Instruct"),
        ],
        "env_var": "SILICONFLOW_API_KEY",
        "requires_key": True,
        "supports_json_mode": True,
    },
    "OPENROUTER": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "deepseek/deepseek-v4.1-flash",
        "models": [
            ("deepseek/deepseek-v4.1-flash", "DeepSeek V4.1 Flash"),
            ("deepseek/deepseek-chat", "DeepSeek Chat"),
            ("google/gemini-2.5-flash", "Gemini 2.5 Flash"),
            ("openai/gpt-4o-mini", "GPT-4o Mini"),
        ],
        "env_var": "OPENROUTER_API_KEY",
        "requires_key": True,
        "supports_json_mode": True,
    },
    "VOLCENGINE_ARK": {
        "label": "火山方舟 Volcengine Ark",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "default_model": "deepseek-v4-1-flash",
        "models": [
            ("deepseek-v4-1-flash", "DeepSeek V4.1 Flash (请按实际接入点/模型名修改)"),
        ],
        "env_var": "ARK_API_KEY",
        "requires_key": True,
        "supports_json_mode": True,
    },
    "OPENAI": {
        "label": "OpenAI 官方 / 兼容中转",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "models": [
            ("gpt-4o-mini", "GPT-4o Mini"),
            ("gpt-4o", "GPT-4o"),
        ],
        "env_var": "OPENAI_API_KEY",
        "requires_key": True,
        "supports_json_mode": True,
    },
    "OLLAMA": {
        "label": "本地 Ollama (永久免费/无需 Key)",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "deepseek-r1:8b",
        "models": [
            ("deepseek-r1:8b", "deepseek-r1:8b"),
            ("qwen2.5:14b", "qwen2.5:14b"),
        ],
        "env_var": "",
        "requires_key": False,
        "supports_json_mode": True,
    },
    "CUSTOM": {
        "label": "自定义 OpenAI 兼容接口",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-flash",
        "models": [],
        "env_var": "AI_ANIMATOR_API_KEY",
        "requires_key": False,
        "supports_json_mode": True,
    },
}


def get_provider_enum_items() -> List[Tuple[str, str, str]]:
    """Return Blender EnumProperty items for provider selection."""
    return [
        (key, cfg["label"], f"Base URL: {cfg['base_url']}")
        for key, cfg in PROVIDER_PRESETS.items()
    ]


# Pure-skeletal quick templates: both Mocap Detail Repair & Simple Skeletal Generation!
PROMPT_TEMPLATES: Dict[str, Dict[str, str]] = {
    "FIX_ARM_RAISE": {
        "label": "【精修】抬高手臂并外展防穿模",
        "mode": "REFINE_LAYER",
        "mask": "ARMS_BOTH",
        "prompt": "保留原有下肢和全身动捕节奏，在此帧区间内把右臂再向前抬高28度并向外展开15度避免穿胸甲，手肘多弯曲15度，右手握紧成拳头，左臂轻微外展10度保持平衡。",
    },
    "FIX_HEAD_LOOK": {
        "label": "【精修】转头看镜头并抬头挺胸",
        "mode": "REFINE_LAYER",
        "mask": "UPPER_BODY",
        "prompt": "保留原动作不动，在此帧区间内让脊柱稍微挺直12度（不再驼背），同时头部向左转25度、微微抬起下巴10度自信直视镜头。",
    },
    "FIX_HAND_SNAP": {
        "label": "【精修】局部叠加右手打响指手势",
        "mode": "REFINE_LAYER",
        "mask": "RIGHT_ARM",
        "prompt": "保持原动作其他部位不变，让右手稍微抬高20度并在区间前半段摆出准备打响指手势(snap_ready)，中段快速甩腕完成打响指(snap_done)，最后平滑回落。",
    },
    "FIX_TORSO_POSTURE": {
        "label": "【精修】修正弯腰驼背与双肩姿态",
        "mode": "REFINE_LAYER",
        "mask": "SPINE_TORSO",
        "prompt": "原动捕上半身过于前倾僵硬，在此区间把脊柱向后挺直15度并稍微向左侧扭转10度，让身姿更有力量感和电影张力。",
    },
    "WAVE_HAND": {
        "label": "【生成】站立自然挥手打招呼",
        "mode": "GENERATE_SIMPLE",
        "mask": "AUTO",
        "prompt": "角色自然站立，重心微移，右手抬起到肩部上方并张开手掌左右轻松挥手打招呼3次，头部略微歪头微笑致意，最后自然放下手臂回到放松站姿。",
    },
    "IDLE_BREATH": {
        "label": "【生成】循环待机呼吸",
        "mode": "GENERATE_SIMPLE",
        "mask": "AUTO",
        "prompt": "制作一段柔和自然的循环待机呼吸动作：双脚微开稳稳踩地，胸腔随呼吸缓慢轻微起伏，双肩和双臂有极自然的放松随动，头部轻微环顾，首尾姿态一致。",
    },
    "NOD_TURN": {
        "label": "【生成】点头致意并微转身",
        "mode": "GENERATE_SIMPLE",
        "mask": "AUTO",
        "prompt": "角色放松站立，先微微向左转头并用力点头致意两次，同时胸口略微转向左侧、左手摊开做邀请手势，最后平稳回正。",
    },
    "SNAP_FINGER": {
        "label": "【生成】霸气抬手打响指",
        "mode": "GENERATE_SIMPLE",
        "mask": "AUTO",
        "prompt": "角色沉稳站立，微蹲蓄力后将右手高高举到胸前斜上方摆出打响指手势，短暂停顿蓄势后干脆利落地打响指并伴随胸膛微震，随后缓缓收手。",
    },
}


def get_template_enum_items() -> List[Tuple[str, str, str]]:
    """Return Blender EnumProperty items for quick skeletal prompt templates."""
    return [
        (key, cfg["label"], cfg["prompt"])
        for key, cfg in PROMPT_TEMPLATES.items()
    ]

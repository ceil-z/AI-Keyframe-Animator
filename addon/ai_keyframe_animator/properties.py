"""Scene-level properties for AI Keyframe Animator UI and state."""


import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from .motion_repair import BODY_MASK_ITEMS
from .presets import get_template_enum_items


class AIAnimLibraryClipItem(bpy.types.PropertyGroup):
    name: StringProperty(name="片段名", default="")
    filepath: StringProperty(name="文件路径", default="", subtype="FILE_PATH")
    size_kb: FloatProperty(name="大小(KB)", default=0.0)
    priority: IntProperty(name="优先级", default=1)


class AIAnimRemovedLibraryClipItem(bpy.types.PropertyGroup):
    name: StringProperty(name="素材名称", default="")
    filepath: StringProperty(name="原始路径", default="", subtype="FILE_PATH")
    recycled_path: StringProperty(name="回收站路径", default="", subtype="FILE_PATH")
    size_kb: FloatProperty(name="大小(KB)", default=0.0)
    priority: IntProperty(name="优先级", default=1)


def _poll_armature_object(self, obj) -> bool:
    return getattr(obj, "type", "") == "ARMATURE"


class AIAnimFlowHMRJobItem(bpy.types.PropertyGroup):
    job_id: StringProperty(name="任务ID", default="")
    name: StringProperty(name="显示名", default="")
    status: StringProperty(name="状态", default="")
    has_fbx: BoolProperty(name="支持FBX", default=False)
    person_count: IntProperty(name="人数", default=0)


class AIAnimFlowHMRCandidateItem(bpy.types.PropertyGroup):
    index: IntProperty(name="人物编号", default=0)
    selected: BoolProperty(name="选中", default=False)
    label: StringProperty(name="说明", default="")
    thumbnail_path: StringProperty(name="缩略图路径", default="", subtype="FILE_PATH")


class AIAnimMultiActorSlotItem(bpy.types.PropertyGroup):
    name: StringProperty(name="角色槽位名", default="角色")
    target_arm: PointerProperty(
        name="目标人物骨架",
        type=bpy.types.Object,
        poll=_poll_armature_object,
        description="选择场景中对应的绑定骨骼角色（Armature）",
    )
    filepath: StringProperty(
        name="动作文件",
        default="",
        subtype="FILE_PATH",
        description="该人物对应的 FlowHMR 多人导出 FBX（或同一多人 FBX 文件 / .hymotion.json）",
    )
    arm_spread_deg: FloatProperty(
        name="手臂外展(°)",
        default=6.0,
        min=-15.0,
        max=35.0,
        step=50,
        precision=1,
        description="针对灭霸等宽胸厚甲角色可略微外展防胸甲穿模（普通角色设 0~4 即可）",
    )
    source_armature_index: IntProperty(
        name="源骨架序号",
        default=0,
        min=0,
        max=16,
        description="若多人导在同一个 FBX 文件里，可分别填 0、1、2 指定读取其中第几套骨架",
    )


class AIAnimStitchClipItem(bpy.types.PropertyGroup):
    name: StringProperty(name="片段名", default="")
    filepath: StringProperty(name="文件路径", default="", subtype="FILE_PATH")
    trim_start: IntProperty(name="裁掉片头帧", default=0, min=0, max=5000)
    trim_end: IntProperty(name="裁掉片尾帧", default=0, min=0, max=5000)
    speed: FloatProperty(name="倍速", default=1.0, min=0.2, max=4.0, step=5, precision=2)
    blend_frames: IntProperty(name="过渡帧数", default=10, min=0, max=120, description="智能模式为惯性修正上限；交叉模式为重叠上限；桥接模式为插入帧数")
    blend_mode: EnumProperty(
        name="过渡方式",
        items=[
            ("CROSSFADE", "相位匹配交叉淡入淡出", "先搜索兼容步态，再短时重叠混合"),
            ("BRIDGE", "动力学无损过渡桥", "保留原始采样帧，补足根骨位移和端点速度"),
            ("SMART", "智能无缝拼接（推荐）", "自动寻找相似动作相位，继承线速度和角速度，短时衰减修正"),
        ],
        default="SMART",
    )
    align_position: BoolProperty(
        name="自动接续位置",
        description="自动把本段起点 XY 位置无缝接到上一段结束位置（彻底告别手动 K 根位置！）",
        default=True,
    )
    align_yaw: BoolProperty(
        name="自动对齐朝向",
        description="自动旋转本段轨迹，使角色朝向顺畅延续上一段结束时的面向",
        default=True,
    )


class AIAnimStitchRecipeItem(bpy.types.PropertyGroup):
    name: StringProperty(name="方案名称", default="")
    payload: StringProperty(name="方案数据", default="")
    clip_count: IntProperty(name="动作数量", default=0, min=0)
    action_name: StringProperty(name="成品动作", default="")
    bake_pending: BoolProperty(name="待生成备份", default=False, options={"HIDDEN"})


class AIKeyframeAnimatorSceneProps(bpy.types.PropertyGroup):
    # Pure-skeletal AI mode: Non-destructive mocap detail repair vs simple motion generation
    skeletal_ai_mode: EnumProperty(
        name="骨骼 AI 模式",
        description="选择是在现有动捕曲线上局部叠加修复细节，还是全新生成一段简单骨骼动作",
        items=[
            (
                "REFINE_LAYER",
                "局部细节修复 (保留原动捕叠加)",
                "保留 HY-Motion / FlowHMR 原全身动捕，仅对选定部位和帧区间做平滑淡入淡出微调（推荐用于修复文生动作细节）",
            ),
            (
                "GENERATE_SIMPLE",
                "全新生成简单骨骼动作",
                "用人形解剖引擎从零生成挥手、待机呼吸、点头、打响指等轻量骨骼动作",
            ),
        ],
        default="REFINE_LAYER",
    )

    refine_body_mask: EnumProperty(
        name="修复部位遮罩",
        description="严格限定只修改指定部位的骨骼，其余部位原动捕 100% 不受影响",
        items=BODY_MASK_ITEMS,
        default="AUTO",
    )

    refine_fade_frames: IntProperty(
        name="首尾过渡帧",
        description="在修复帧区间的开头和结尾自动做 C2 平滑淡入淡出，确保与前后原动捕零跳变衔接",
        default=8,
        min=0,
        max=60,
    )

    repair_smooth_strength: FloatProperty(
        name="去抖强度",
        description="本地四元数高斯平滑强度（0.3 轻微去抖 ~ 0.8 强力顺滑，0 API 消耗）",
        default=0.60,
        min=0.1,
        max=1.0,
        step=5,
        precision=2,
    )

    repair_arm_delta_deg: FloatProperty(
        name="局部外展(°)",
        description="只在选定帧区间内把手臂向外展开(+)/向内收拢(-)的角度，防厚甲穿模，0 API 消耗",
        default=12.0,
        min=-45.0,
        max=60.0,
        step=100,
        precision=1,
    )

    repair_arm_side: EnumProperty(
        name="手臂",
        items=[
            ("BOTH", "双臂", "同时微调左右上臂外展"),
            ("LEFT", "左臂", "只微调左上臂"),
            ("RIGHT", "右臂", "只微调右上臂"),
        ],
        default="BOTH",
    )

    # Motion prompt input
    prompt: StringProperty(
        name="骨骼动作/修复描述",
        description="描述要局部修复的骨骼细节（如抬高右臂、转头看镜头、握拳）或要生成的简单骨骼动作",
        default="",
    )

    use_text_block: BoolProperty(
        name="多行文本模式",
        description="从 Blender 文本编辑器中的指定文本块读取多行骨骼动作描述",
        default=False,
    )

    prompt_text_block: PointerProperty(
        name="提示词文本块",
        type=bpy.types.Text,
        description="包含多行骨骼动作描述的 Blender 文本块",
    )

    prompt_template: EnumProperty(
        name="快捷示例",
        description="选择一个常见骨骼修复或简单动作模板快速填入",
        items=get_template_enum_items(),
        default="FIX_ARM_RAISE",
    )

    # Frame range
    frame_start: IntProperty(
        name="起始帧",
        description="AI 生成关键帧的起始帧",
        default=1,
        min=-100000,
        max=100000,
    )

    frame_end: IntProperty(
        name="结束帧",
        description="AI 生成关键帧的结束帧",
        default=48,
        min=-100000,
        max=100000,
    )

    # Apply strategy
    apply_mode: EnumProperty(
        name="写入模式",
        description="如何将生成的关键帧写入到时间轴",
        items=[
            ("OVERWRITE_RANGE", "覆盖范围内旧帧", "先清除目标帧范围内对应通道的旧关键帧，再写入新关键帧"),
            ("MERGE", "增量合并 / 微调", "保留其它帧已有关键帧，仅新增或更新 AI 返回的关键帧"),
            ("APPEND", "追加到起始帧后", "确保生成的动作从起始帧开始向后衔接"),
        ],
        default="OVERWRITE_RANGE",
    )

    transform_mode: EnumProperty(
        name="变换基准",
        description="提示模型优先使用相对当前姿态的变化量还是绝对坐标",
        items=[
            ("AUTO", "智能自动", "由 AI 根据语义自动选择相对(delta)或绝对(absolute)模式"),
            ("DELTA", "相对当前姿态", "优先以当前物体/骨骼姿态为基准输出偏移量（推荐角色动画）"),
            ("ABSOLUTE", "绝对数值", "优先输出场景中的绝对位置/角度/数值"),
        ],
        default="AUTO",
    )

    auto_apply: BoolProperty(
        name="生成后自动 K 帧",
        description="收到 AI 响应后立即自动写入关键帧；取消勾选则仅输出 JSON 供预览后再手动应用",
        default=True,
    )

    jump_to_start: BoolProperty(
        name="完成后跳回起始帧",
        description="写入关键帧后自动将时间轴定位到起始帧，方便直接按空格播放预览",
        default=False,
    )

    use_history: BoolProperty(
        name="连续对话微调",
        description="携带最近几轮提示词与生成结果，支持“跳高一点”“再加个缓冲”等迭代修改",
        default=True,
    )

    auto_chunk_long_anim: BoolProperty(
        name="长动画自动分段无缝续写",
        description="当帧范围超过单段上限时，自动规划分镜并逐段无缝衔接生成，确保数百帧超长复杂动作不截断、不出错",
        default=True,
    )

    chunk_frame_span: IntProperty(
        name="单段帧跨度",
        description="超过该帧数时自动启用多段无缝生成（默认 96 帧 ≈ 4秒）",
        default=96,
        min=32,
        max=300,
    )

    protect_fk_bones: BoolProperty(
        name="FK 骨骼防脱臼保护",
        description="自动拦截非根骨/非IK子骨骼的异常位移，防止 FBX 角色手臂或头部脱离身体",
        default=True,
    )

    enable_hand_gestures: BoolProperty(
        name="启用手指手势自动驱动",
        description="人形引擎自动驱动手指做握拳/张手/打响指等手势；若某套特殊模型的指骨权重异常可取消勾选",
        default=True,
    )

    # Skeletal context extraction toggles (pure-skeletal v3.0 — no camera/light/shape_key bloat)
    include_armature_bones_in_object_mode: BoolProperty(
        name="物体模式识别骨架骨骼",
        description="在物体模式选中骨架（或蒙皮角色网格）时自动识别其核心骨骼；姿态模式则精确识别选中骨骼",
        default=True,
    )

    skip_minor_bones: BoolProperty(
        name="跳过手指与末端辅助骨",
        description="在物体模式自动跳过手指骨与 *_End 末端辅助骨以减少 Token（手指手势仍可由人形引擎自动驱动）",
        default=True,
    )

    include_existing_keyframes: BoolProperty(
        name="读取区间内已有动捕摘要",
        description="检测目标帧范围内已有的骨骼动捕曲线摘要发送给 AI，便于精准衔接与局部修复",
        default=True,
    )

    # UI collapsible flags
    show_scope_options: BoolProperty(
        name="骨骼识别设置",
        default=False,
    )

    show_model_quick_config: BoolProperty(
        name="快捷模型设置",
        default=False,
    )

    # Runtime state & results
    is_running: BoolProperty(
        name="正在生成",
        default=False,
    )

    status_message: StringProperty(
        name="当前状态",
        default="就绪：选中人物骨架（或蒙皮网格），可局部精修动捕或生成简单动作",
    )

    last_summary: StringProperty(
        name="上次生成摘要",
        default="",
    )

    last_error: StringProperty(
        name="上次错误信息",
        default="",
    )

    last_warnings: StringProperty(
        name="上次警告",
        default="",
    )

    last_plan_json: StringProperty(
        name="上次动画 JSON",
        default="",
    )

    history_json: StringProperty(
        name="对话历史 JSON",
        default="[]",
    )

    # ===== v2.0 Motion Library & Seamless Movie Stitcher Properties =====
    motion_library_dir: StringProperty(
        name="动作库目录",
        description="选择 FlowHMR 的 output/web_jobs 目录或任意存放 FBX/BVH 动捕片段的文件夹",
        default="",
        subtype="DIR_PATH",
    )

    library_clips: CollectionProperty(type=AIAnimLibraryClipItem)
    library_active_index: IntProperty(name="库选中索引", default=0)
    library_removed: CollectionProperty(type=AIAnimRemovedLibraryClipItem)
    library_removed_index: IntProperty(name="已移除素材索引", default=0, min=0)
    library_show_removed: BoolProperty(name="展开素材回收站", default=False)

    stitch_clips: CollectionProperty(type=AIAnimStitchClipItem)
    stitch_active_index: IntProperty(name="队列选中索引", default=0, min=0)
    stitch_show_library: BoolProperty(name="展开动捕素材库", default=True)
    stitch_show_queue: BoolProperty(name="展开拼接队列", default=True)
    stitch_show_projects: BoolProperty(name="展开拼接工程", default=True)
    stitch_library_rows: IntProperty(name="素材库显示行数", default=6, min=3, max=40)
    stitch_queue_rows: IntProperty(name="队列显示行数", default=8, min=3, max=60,
        description="仅改变列表可视高度，不限制队列总段数")
    stitch_queue_search: StringProperty(name="搜索队列", default="")
    stitch_library_search: StringProperty(name="搜索素材库", default="")
    stitch_jump_index: IntProperty(name="跳转段号", default=1, min=1)
    stitch_recipe_name: StringProperty(name="方案名称", default="长动作")
    stitch_recipes: CollectionProperty(type=AIAnimStitchRecipeItem)
    stitch_recipe_index: IntProperty(name="方案索引", default=0, min=0)
    stitch_director_append: BoolProperty(name="AI排片追加", default=True,
        description="开启则AI排片追加到现有队列；关闭则先备份旧队列再替换")


    stitch_start_frame: IntProperty(
        name="起始帧",
        description="拼接后长动画写入时间轴的起始帧",
        default=1,
        min=-100000,
        max=100000,
    )

    stitch_arm_spread_deg: FloatProperty(
        name="手臂防穿模外展(°)",
        description="针对灭霸等宽胸厚甲角色，让双臂略微外展防止穿入胸甲（普通瘦体型角色设 0 即可）",
        default=8.0,
        min=-15.0,
        max=35.0,
        step=50,
        precision=1,
    )

    stitch_search_frames: IntProperty(name="相位搜索范围", default=12, min=0, max=60,
        description="智能/交叉模式每个接缝允许额外裁切的头尾总帧数，各片段最多三分之一；0 禁用自动裁切")
    stitch_adaptive_transition: BoolProperty(name="自适应过渡", default=True,
        description="智能和交叉模式优先短过渡，桥接帧数保持不变")
    stitch_foot_lock: BoolProperty(name="接缝支撑脚锁定", default=True,
        description="仅对接缝附近检测到的低速支撑脚实施有限双骨骼 IK 修正；腾空脚不锁定")
    stitch_auto_ground_seams: BoolProperty(
        name="接缝防穿地贴合",
        description="在过渡接缝区自动修正脚底高度，防止交叉融合时脚掌陷入地面",
        default=True,
    )

    stitch_keep_current_pos: BoolProperty(
        name="从角色当前位置起步",
        description="勾选则从角色当前所在坐标开始衔接整条长动作，否则从骨架原点起步",
        default=False,
    )

    stitch_director_prompt: StringProperty(
        name="AI 导演编排指令",
        description="输入电影剧情（如“先登场走近，再热舞，最后帅气踢腿收尾”），让 AI 自动从动作库挑片排期",
        default="",
    )

    stitch_status: StringProperty(
        name="拼接状态",
        default="选择 FlowHMR/HY-Motion 动作库或添加多个 FBX/BVH/JSON，即可一键无缝拼接长动作",
    )

    # ===== v2.1 HY-Motion 1.0 Cloud Text-to-Mocap + DeepSeek Story Director =====
    t2m_prompt: StringProperty(
        name="文字动捕剧情",
        description="输入任意单个动作或完整电影长剧情（如“先跳街舞，再做托马斯旋转，最后霸气迈步出拳”），支持中文和英文",
        default="",
    )

    t2m_mode: EnumProperty(
        name="生成模式",
        items=[
            ("STORY_LONG", "电影长剧情自动拆段", "由 DeepSeek 自动拆成多段真动捕并逐段云端生成、无缝接续拼接"),
            ("SINGLE_CLIP", "单段真动捕生成", "按文字生成 1 段 0.5~12 秒真动捕片段并永久保存到动作库"),
        ],
        default="STORY_LONG",
    )

    t2m_clip_duration: FloatProperty(
        name="单段时长(秒)",
        description="单段模式的目标时长，或长剧情模式的参考每段时长（HY-Motion 支持 0.5~12 秒）",
        default=4.5,
        min=1.0,
        max=11.0,
        step=50,
        precision=1,
    )

    t2m_max_segments: IntProperty(
        name="最多拆段数",
        description="电影长剧情最多拆分成几段真动捕连续拼接（建议 2~4 段，每段 3~8 秒）",
        default=3,
        min=1,
        max=8,
    )

    t2m_seed: IntProperty(
        name="随机种子",
        description="0 表示每次随机生成不同变体；填固定正整数（如 42）可复现相同动作并命中本地缓存",
        default=0,
        min=0,
        max=999999,
    )

    t2m_auto_stitch: BoolProperty(
        name="生成后自动拼接到选中角色",
        description="所有云端动捕段生成完毕后，自动重定向、接续位移朝向并丝滑拼接到当前选中的人物骨架",
        default=True,
    )

    t2m_append_to_queue: BoolProperty(
        name="追加到现有拼接队列",
        description="勾选则追加到下方现有队列末尾；取消则自动备份旧队列后替换",
        default=True,
    )

    show_t2m_settings: BoolProperty(
        name="HY-Motion 接口设置",
        default=False,
    )

    t2m_is_running: BoolProperty(
        name="文生动作运行中",
        default=False,
    )

    t2m_status: StringProperty(
        name="文生动作状态",
        default="就绪：选中人物骨架，输入动作或电影长剧情即可免参考视频生成 30fps 真动捕！",
    )

    t2m_last_summary: StringProperty(
        name="上次分镜摘要",
        default="",
    )

    t2m_last_error: StringProperty(
        name="上次文生动作错误",
        default="",
    )

    # ===== v2.2 Local FlowHMR MCP Bridge Properties =====
    flowhmr_video_path: StringProperty(
        name="动作视频文件",
        description="选择本机动作参考视频（mp4 / mov / avi / mkv / webm），提交给本机 FlowHMR 自动动捕",
        default="",
        subtype="FILE_PATH",
    )

    flowhmr_selection_policy: EnumProperty(
        name="视频选人模式",
        items=[
            ("automatic", "自动选主角（单人视频推荐）", "自动锁定默认主角，全程无人值守完成动捕与拼接"),
            ("explicit", "手动选人 / 多人同捕（多人或拥抱）", "检测到多人时暂停并拉取缩略图，可勾选 1 人或同时勾选多人（也支持在 FlowHMR 窗口直接点选）"),
        ],
        default="automatic",
    )

    flowhmr_waiting_selection: BoolProperty(
        name="等待选人",
        default=False,
    )

    flowhmr_waiting_job_id: StringProperty(
        name="待选人任务ID",
        default="",
    )

    flowhmr_candidates: CollectionProperty(type=AIAnimFlowHMRCandidateItem)

    flowhmr_static_camera: BoolProperty(
        name="固定机位",
        description="视频机位基本固定时勾选（更快更稳）；手持跟拍/运镜视频取消勾选启用运动相机估计",
        default=True,
    )

    flowhmr_postprocess: BoolProperty(
        name="脚步贴地修正",
        description="开启 FlowHMR 接触修正与强力脚步锁定，减少滑步",
        default=True,
    )

    flowhmr_hamer: BoolProperty(
        name="HaMeR 手指精修",
        description="开启手部精细追踪（需要已下载 HaMeR 模型，速度略慢但手势更细）",
        default=False,
    )

    flowhmr_steps: IntProperty(
        name="采样步数",
        description="FlowHMR 扩散推理步数（默认 20，越高越细但耗时增加）",
        default=20,
        min=1,
        max=100,
    )

    flowhmr_start_frame: IntProperty(
        name="起始帧(30fps)",
        description="从视频 30fps 的第几帧开始动捕（0 表示从头）",
        default=0,
        min=0,
        max=100000,
    )

    flowhmr_end_frame: IntProperty(
        name="结束帧(0=全部)",
        description="截断到 30fps 视频的第几帧（填 0 表示处理整段视频）",
        default=0,
        min=0,
        max=100000,
    )

    flowhmr_auto_stitch: BoolProperty(
        name="完成后自动拼接",
        description="FlowHMR 导出 FBX 后，自动将下方拼接队列无缝接续烘焙到当前选中人物骨架",
        default=True,
    )

    flowhmr_append_to_queue: BoolProperty(
        name="追加到拼接队列",
        description="勾选则自动追加到现有队列末尾（可直接与 HY-Motion / 其它视频动捕混拼）；取消则替换队列",
        default=True,
    )

    flowhmr_jobs: CollectionProperty(type=AIAnimFlowHMRJobItem)
    flowhmr_job_active_index: IntProperty(name="FlowHMR 任务选中索引", default=0)

    show_flowhmr_settings: BoolProperty(
        name="FlowHMR MCP 设置",
        default=False,
    )

    flowhmr_is_running: BoolProperty(
        name="FlowHMR 运行中",
        default=False,
    )

    flowhmr_status: StringProperty(
        name="FlowHMR 状态",
        default="启动本机 FlowHMR 并开启顶栏「MCP → 启动服务」，即可在 Blender 内一键视频动捕并无缝接续！",
    )

    flowhmr_last_error: StringProperty(
        name="FlowHMR 错误",
        default="",
    )

    # ===== v2.3 Multi-Actor Shared-World Interaction Properties (Hugs, Duets, Combat) =====
    multi_actor_slots: CollectionProperty(type=AIAnimMultiActorSlotItem)
    multi_actor_active_index: IntProperty(name="多人槽位索引", default=0)

    multi_actor_start_frame: IntProperty(
        name="起始帧",
        description="多人同场互动动画写入时间轴的起始帧",
        default=1,
        min=-100000,
        max=100000,
    )

    multi_actor_spacing_cm: FloatProperty(
        name="人物间距微调(cm)",
        description="正值拉开两人间距防止厚重盔甲（如灭霸）拥抱穿模；负值拉近接触距离；0 为原片精确相对距离",
        default=0.0,
        min=-40.0,
        max=60.0,
        step=50,
        precision=1,
    )

    multi_actor_scale_mode: EnumProperty(
        name="缩放基准",
        items=[
            ("AVERAGE", "平均身高统一缩放 (推荐)", "所有角色共享平均身高步幅比例，保证拥抱/击打接触点精准对齐"),
            ("ACTOR_0", "跟随角色 1 身高", "以第 1 个槽位角色的身高比例缩放整场走位"),
        ],
        default="AVERAGE",
    )

    multi_actor_status: StringProperty(
        name="多人互动状态",
        default="绑定 2 个及以上角色骨架与对应多人动捕 FBX，即可保留精确相对站位与时间同步生成拥抱/双人互动！",
    )

"""Blender Operators & Async Timer Runner for HY-Motion 1.0 Text-to-Mocap + AI Story Director."""


from typing import List, Optional

import bpy
from bpy.props import EnumProperty, BoolProperty

from .library_removal import filter_entries
from .queue_projects import backup_queue, bake_current_queue
from .compat import check_online_access_allowed, tag_animation_areas_redraw
from .motion_stitcher import ClipSpec, scan_motion_library, stitch_motion_clips
from .preferences import get_addon_preferences
from .t2m_client import AsyncT2MTask, test_t2m_connection, fallback_config


_ACTIVE_T2M_TASK: Optional[AsyncT2MTask] = None

T2M_STORY_EXAMPLES = {
    "STREET_FLARE_PUNCH": "先跳一段活力十足的律动街舞，接着来一记凌厉的跆拳道高踢腿，最后稳稳落地向前霸气直拳收尾",
    "MARTIAL_ARTS": "先稳步向前走近并摆出拳击架势，接着闪避后连续左右出拳，随后跃起落地抱拳收势",
    "SINGLE_FLARE": "原地流畅地打一套刚柔并济的太极拳动作，重心平稳移动，双臂圆融划弧",
    "SINGLE_DANCE": "节奏感极强的街舞律动，伴随双臂挥舞、律动踏步与转身",
}


def _find_target_armature(context, preferred_name: str = ""):
    if preferred_name:
        obj = bpy.data.objects.get(preferred_name)
        if obj and obj.type == "ARMATURE":
            return obj
    act = getattr(context, "active_object", None)
    if act and act.type == "ARMATURE":
        return act
    for obj in getattr(context, "selected_objects", []) or []:
        if obj.type == "ARMATURE":
            return obj
    if act and getattr(act, "parent", None) and act.parent.type == "ARMATURE":
        return act.parent
    return None


def _refresh_library_list(props, folder: str) -> None:
    if not folder:
        return
    if not props.motion_library_dir.strip():
        props.motion_library_dir = folder
    scan_dir = bpy.path.abspath(props.motion_library_dir).strip() or folder
    found = scan_motion_library(scan_dir)
    # Also ensure clips from `folder` are visible if user had a different folder open
    if scan_dir != folder:
        extra = scan_motion_library(folder)
        existing_paths = {e["filepath"] for e in found}
        for e in extra:
            if e["filepath"] not in existing_paths:
                found.insert(0, e)
    found = filter_entries(props, found)
    props.library_clips.clear()
    for entry in found:
        item = props.library_clips.add()
        item.name = entry["name"]
        item.filepath = entry["filepath"]
        item.size_kb = float(entry["size_kb"])
        item.priority = int(entry["priority"])
    props.library_active_index = 0


def _poll_t2m_task() -> Optional[float]:
    """`bpy.app.timers` callback polling the background HY-Motion generation task on the main thread."""
    global _ACTIVE_T2M_TASK
    task = _ACTIVE_T2M_TASK
    if task is None:
        return None

    context = bpy.context
    scene = getattr(context, "scene", None)
    props = getattr(scene, "ai_keyframe_animator", None) if scene else None

    done, result, error, progress_msg = task.snapshot()

    if not done:
        if props is not None:
            props.t2m_is_running = True
            props.t2m_status = f"{progress_msg} ({task.elapsed}s)"
        tag_animation_areas_redraw(context)
        return 0.2

    _ACTIVE_T2M_TASK = None
    if props is None:
        return None

    props.t2m_is_running = False

    if task.cancel_event.is_set():
        props.t2m_status = "已取消本次文字生成骨骼动作任务。"
        tag_animation_areas_redraw(context)
        return None

    if error or result is None or not result.clips:
        props.t2m_last_error = error or "未收到有效的动作结果。"
        props.t2m_status = "生成失败，请查看下方错误详情。"
        tag_animation_areas_redraw(context)
        return None

    props.t2m_last_error = ""
    props.t2m_last_summary = result.summary
    meta = task.metadata

    # 1. Refresh Motion Library so generated `.hymotion.json` clips are permanently reusable!
    try:
        _refresh_library_list(props, result.cache_dir)
    except Exception:
        pass

    # 2. Populate or append to Stitch Queue
    if not meta.get("append_to_queue", True):
        try:
            backup_queue(context, "HY-Motion替换前")
        except Exception as exc:
            props.stitch_status = f"旧队列备份失败，保留旧队列并追加新动作：{exc}"
        else:
            props.stitch_clips.clear()

    for clip in result.clips:
        dst = props.stitch_clips.add()
        label={"FREE_PROCEDURAL":"程序化 CPU","FREE_MDM":"MDM CPU","FREE_DIP":"DiP CPU","HY_MOTION_LOCAL_BRIDGE":"HY-Motion 本地","HY_MOTION_COMFYUI":"HY-Motion ComfyUI","HY_MOTION_HF_OFFICIAL":"HY-Motion HF","HY_MOTION_MODELSCOPE":"HY-Motion 魔搭","HY_MOTION_CUSTOM":"HY-Motion 独立服务"}.get(clip.backend,"HY-Motion")
        dst.name = f"[{label}] {clip.title}"
        dst.filepath = clip.filepath
        dst.trim_start = 0
        dst.trim_end = 0
        dst.speed = float(clip.speed)
        dst.blend_frames = int(clip.blend_frames)
        dst.blend_mode = str(clip.blend_mode)
        dst.align_position = bool(clip.align_position)
        dst.align_yaw = bool(clip.align_yaw)

    props.stitch_active_index = max(0, len(props.stitch_clips) - 1)
    props.stitch_queue_search = ""

    cached_cnt = sum(1 for c in result.clips if c.from_cache)
    cache_note = f"（其中 {cached_cnt} 段命中本地缓存）" if cached_cnt else ""
    warn_note = f"\n注意：{'；'.join(result.warnings)}" if result.warnings else ""

    # 3. Auto-stitch onto target Armature if enabled!
    if meta.get("auto_stitch", True):
        target_arm = _find_target_armature(context, meta.get("target_arm_name", ""))
        if target_arm is None:
            props.t2m_status = (
                f"已生成 {len(result.clips)} 段骨骼动作并入队 ({result.elapsed_sec}s{cache_note})，"
                f"但未找到目标骨架，请选中骨架后点下方“一键无缝拼接”。{warn_note}"
            )
            tag_animation_areas_redraw(context)
            return None

        specs: List[ClipSpec] = [
            ClipSpec(
                filepath=bpy.path.abspath(it.filepath),
                name=it.name,
                trim_start=int(it.trim_start),
                trim_end=int(it.trim_end),
                speed=float(it.speed),
                blend_frames=int(it.blend_frames),
                blend_mode=str(it.blend_mode),
                align_position=bool(it.align_position),
                align_yaw=bool(it.align_yaw),
            )
            for it in props.stitch_clips
        ]
        try:
            report = bake_current_queue(
                context=context,
                target_arm=target_arm,
                clips=specs,
                start_frame=int(props.stitch_start_frame),
                clear_existing=True,
                auto_ground_seams=bool(props.stitch_auto_ground_seams),
                keep_start_at_current_pos=bool(props.stitch_keep_current_pos),
                arm_spread_deg=float(props.stitch_arm_spread_deg),
            )
            try:
                bpy.ops.ed.undo_push(message="HY-Motion AI Movie Stitch")
            except Exception:
                pass
            seams_str = f"，{len(report.seam_frames)} 个接缝" if report.seam_frames else ""
            msg = (
                f"长动作完成！生成 {len(result.clips)} 段并无缝拼接共 {report.clips_stitched} 段 → "
                f"帧 {report.frame_start}~{report.frame_end}（{report.total_frames} 帧 / {report.bones_animated} 骨骼"
                f"{seams_str}，总耗时 {result.elapsed_sec}s{cache_note}）{warn_note}"
            )
            props.t2m_status = msg
            props.stitch_status = msg
        except Exception as exc:
            props.t2m_last_error = f"骨骼动作已生成并保存至动作库，但自动拼接失败：{exc}"
            props.t2m_status = "生成完成但自动拼接出错，可在下方拼接队列手动重试。"
    else:
        props.t2m_status = (
            f"已生成 {len(result.clips)} 段骨骼动作并存入动作库与队列 ({result.elapsed_sec}s{cache_note})，"
            f"可微调顺序/倍速后点击“一键无缝拼接”。{warn_note}"
        )

    tag_animation_areas_redraw(context)
    return None


def cancel_active_t2m_generation() -> None:
    """Cancel any running HY-Motion task and unregister its polling timer."""
    global _ACTIVE_T2M_TASK
    if _ACTIVE_T2M_TASK is not None:
        _ACTIVE_T2M_TASK.cancel()
        _ACTIVE_T2M_TASK = None
    try:
        if bpy.app.timers.is_registered(_poll_t2m_task):
            bpy.app.timers.unregister(_poll_t2m_task)
    except Exception:
        pass


class AI_ANIM_OT_t2m_generate(bpy.types.Operator):
    bl_idname = "ai_anim.t2m_generate"
    bl_label = "文字生成骨骼动作"
    bl_description = "使用当前本地或云端动作引擎，生成骨骼动作并保存到素材库与拼接队列"
    bl_options = {"REGISTER"}

    def execute(self, context):
        global _ACTIVE_T2M_TASK
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)

        if _ACTIVE_T2M_TASK is not None and not _ACTIVE_T2M_TASK.done:
            self.report({"WARNING"}, "已有文字骨骼动作任务正在运行，请等待或先取消。")
            return {"CANCELLED"}

        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置。")
            return {"CANCELLED"}

        story = (props.t2m_prompt or "").strip()
        if not story:
            self.report({"WARNING"}, "请先输入动作描述或电影剧情（可点右侧“示例”快速体验）。")
            return {"CANCELLED"}

        target_arm = _find_target_armature(context)
        if props.t2m_auto_stitch and target_arm is None:
            self.report({"ERROR"}, "已开启“生成后自动拼接”，请先在 3D 视图中选中目标人物的骨架 (Armature)！")
            return {"CANCELLED"}

        try:
            t2m_cfg = prefs.build_t2m_config(fallback_dir=props.motion_library_dir)
        except Exception as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}

        # Direct English mode bypasses the language-model API, not just its token.
        llm_cfg = None if prefs.t2m_direct_english or t2m_cfg.free_only else prefs.build_llm_config()
        single_mode = props.t2m_mode == "SINGLE_CLIP"

        props.t2m_is_running = True
        props.t2m_last_error = ""
        props.t2m_status = "正在启动所选文字动作后端..."

        task = AsyncT2MTask(
            t2m_config=t2m_cfg,
            llm_config=llm_cfg,
            story_prompt=story,
            single_clip_mode=single_mode,
            default_duration_sec=float(props.t2m_clip_duration),
            max_segments=int(props.t2m_max_segments),
            explicit_seed=int(props.t2m_seed),
            direct_english=bool(prefs.t2m_direct_english or t2m_cfg.free_only),
            metadata={
                "auto_stitch": bool(props.t2m_auto_stitch),
                "append_to_queue": bool(props.t2m_append_to_queue),
                "target_arm_name": target_arm.name if target_arm else "",
            },
        )
        _ACTIVE_T2M_TASK = task
        task.start()

        if not bpy.app.timers.is_registered(_poll_t2m_task):
            bpy.app.timers.register(_poll_t2m_task, first_interval=0.15)

        tag_animation_areas_redraw(context)
        self.report({"INFO"}, "已提交动作生成任务，视图可自由操作...")
        return {"FINISHED"}


class AI_ANIM_OT_t2m_cancel(bpy.types.Operator):
    bl_idname = "ai_anim.t2m_cancel"
    bl_label = "取消文字骨骼动作"
    bl_description = "停止等待当前后端任务；服务器上的任务可能仍需在服务端取消"

    def execute(self, context):
        cancel_active_t2m_generation()
        props = context.scene.ai_keyframe_animator
        props.t2m_is_running = False
        props.t2m_status = "已取消当前文字骨骼动作任务。"
        tag_animation_areas_redraw(context)
        self.report({"INFO"}, props.t2m_status)
        return {"FINISHED"}


class AI_ANIM_OT_test_t2m_connection(bpy.types.Operator):
    bl_idname = "ai_anim.test_t2m_connection"
    bl_label = "测试 HY-Motion 服务连接"
    bl_description = "验证所选后端是否在线、模型及接口是否匹配；不消耗推理配额"
    test_backup: BoolProperty(default=False,options={"HIDDEN"})

    def execute(self, context):
        prefs = get_addon_preferences(context)
        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置。")
            return {"CANCELLED"}
        try:
            cfg = prefs.build_t2m_config()
            if self.test_backup:
                cfg=fallback_config(cfg)
                if cfg is None:
                    raise ValueError("未配置备用后端")
            ok, msg = test_t2m_connection(cfg)
        except Exception as exc:
            ok,msg=False,str(exc)
        props = getattr(context.scene, "ai_keyframe_animator", None)
        if props is not None:
            props.t2m_status = msg
            props.t2m_last_error = "" if ok else msg
        self.report({"INFO" if ok else "ERROR"}, msg)
        return {"FINISHED" if ok else "CANCELLED"}


class AI_ANIM_OT_fill_t2m_example(bpy.types.Operator):
    bl_idname = "ai_anim.fill_t2m_example"
    bl_label = "填入电影剧情示例"
    bl_description = "一键填入适合 HY-Motion 1.0 的中文动作或长剧情示例"

    preset_key: EnumProperty(
        items=[
            ("STREET_FLARE_PUNCH", "街舞+托马斯+出拳", ""),
            ("MARTIAL_ARTS", "武术走近+旋踢+抱拳", ""),
            ("SINGLE_FLARE", "单段托马斯全旋", ""),
            ("SINGLE_DANCE", "单段律动街舞", ""),
            ("FREE_SEQUENCE", "走路/转身/挥手", ""),
            ("SINGLE_FREE_SQUAT", "下蹲", ""),
            ("SINGLE_MDM_RAISE", "英文抬手", ""),
            ("MDM_SEQUENCE", "英文长动作", ""),
        ],
        default="STREET_FLARE_PUNCH",
    )

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        local_examples={"FREE_SEQUENCE":"走路\n转身\n挥手","SINGLE_FREE_SQUAT":"下蹲","SINGLE_MDM_RAISE":"A person slowly raises both arms.","MDM_SEQUENCE":"A person walks forward.\nA person turns around.\nA person waves with the right hand."}
        props.t2m_prompt = local_examples.get(self.preset_key, T2M_STORY_EXAMPLES.get(self.preset_key, T2M_STORY_EXAMPLES["STREET_FLARE_PUNCH"]))
        if self.preset_key.startswith("SINGLE_"):
            props.t2m_mode = "SINGLE_CLIP"
        else:
            props.t2m_mode = "STORY_LONG"
        return {"FINISHED"}

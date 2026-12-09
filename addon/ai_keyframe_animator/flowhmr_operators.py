"""Blender Operators, UILists & Async Timer Runner for local FlowHMR MCP Bridge & Multi-Actor Interaction."""


import os
import subprocess
from pathlib import Path
from typing import Any, List, Optional

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty

from .library_removal import filter_entries
from .queue_projects import backup_queue, bake_current_queue
from .compat import tag_animation_areas_redraw
from .flowhmr_client import (
    AsyncFlowHMRTask,
    FlowHMRClient,
    FlowHMRVideoParams,
)
from .motion_stitcher import (
    ClipSpec,
    MultiActorSlotSpec,
    retarget_multi_actor_scene,
    scan_motion_library,
    stitch_motion_clips,
)
from .preferences import get_addon_preferences


_ACTIVE_FLOWHMR_TASK: Optional[AsyncFlowHMRTask] = None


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


def _collect_selected_armatures(context) -> List[Any]:
    arms = []
    seen = set()
    act = getattr(context, "active_object", None)
    if act and act.type == "ARMATURE":
        arms.append(act)
        seen.add(act.name)
    for obj in getattr(context, "selected_objects", []) or []:
        if obj.type == "ARMATURE" and obj.name not in seen:
            arms.append(obj)
            seen.add(obj.name)
        elif obj.type == "MESH" and obj.parent and obj.parent.type == "ARMATURE" and obj.parent.name not in seen:
            arms.append(obj.parent)
            seen.add(obj.parent.name)
    return arms


def _open_image_in_editor(context, image_path: str) -> bool:
    """Load an image file and display it in an existing or floating Image Editor window."""
    if not image_path or not Path(image_path).is_file():
        return False
    try:
        img = bpy.data.images.load(image_path, check_existing=True)
        img.reload()
    except Exception:
        return False

    wm = getattr(context, "window_manager", None) or getattr(bpy.context, "window_manager", None)
    if wm is None:
        return False

    for win in wm.windows:
        scr = getattr(win, "screen", None)
        if not scr:
            continue
        for area in scr.areas:
            if area.type == "IMAGE_EDITOR":
                area.spaces.active.image = img
                area.tag_redraw()
                return True

    try:
        prev_wins = set(wm.windows)
        bpy.ops.wm.window_new()
        new_wins = [w for w in wm.windows if w not in prev_wins]
        tw = new_wins[-1] if new_wins else wm.windows[-1]
        if tw and tw.screen and tw.screen.areas:
            area = tw.screen.areas[0]
            area.type = "IMAGE_EDITOR"
            area.spaces.active.image = img
            area.tag_redraw()
            return True
    except Exception:
        pass
    return False


def _refresh_library_with_export_dir(props, export_dir: str) -> None:
    if not export_dir:
        return
    if not props.motion_library_dir.strip():
        props.motion_library_dir = export_dir
    scan_dir = bpy.path.abspath(props.motion_library_dir).strip() or export_dir
    found = scan_motion_library(scan_dir)
    if scan_dir != export_dir:
        extra = scan_motion_library(export_dir)
        seen = {e["filepath"] for e in found}
        for e in extra:
            if e["filepath"] not in seen:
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


def _sync_waiting_candidates_to_props(props, task: AsyncFlowHMRTask) -> None:
    waiting, jid, cands = task.waiting_snapshot()
    if waiting and cands:
        need_populate = (
            not props.flowhmr_waiting_selection
            or props.flowhmr_waiting_job_id != jid
            or len(props.flowhmr_candidates) != len(cands)
        )
        props.flowhmr_waiting_selection = True
        props.flowhmr_waiting_job_id = jid
        if need_populate:
            props.flowhmr_candidates.clear()
            for idx, c in enumerate(cands):
                item = props.flowhmr_candidates.add()
                item.index = int(c.index)
                # Default check first 2 candidates when >=2 people detected (convenient for 2-person hug/duet!)
                item.selected = (idx == 0) if len(cands) == 1 else (idx < 2)
                fr_info = f"F{c.start}~{c.end} ({c.num_frames}帧)" if c.num_frames else ""
                item.label = f"人物 #{c.index}  {fr_info}".strip()
                item.thumbnail_path = c.thumbnail_path
    else:
        if props.flowhmr_waiting_selection:
            props.flowhmr_waiting_selection = False
            props.flowhmr_candidates.clear()


def _poll_flowhmr_task() -> Optional[float]:
    """`bpy.app.timers` callback polling active FlowHMR MCP job/export on Blender's main thread."""
    global _ACTIVE_FLOWHMR_TASK
    task = _ACTIVE_FLOWHMR_TASK
    if task is None:
        return None

    context = bpy.context
    scene = getattr(context, "scene", None)
    props = getattr(scene, "ai_keyframe_animator", None) if scene else None

    done, result, error, progress_msg = task.snapshot()

    if not done:
        if props is not None:
            props.flowhmr_is_running = True
            props.flowhmr_status = f"{progress_msg} ({task.elapsed}s)"
            _sync_waiting_candidates_to_props(props, task)
        tag_animation_areas_redraw(context)
        return 0.25

    _ACTIVE_FLOWHMR_TASK = None
    if props is None:
        return None

    props.flowhmr_is_running = False
    props.flowhmr_waiting_selection = False
    props.flowhmr_candidates.clear()

    if task.cancel_event.is_set():
        props.flowhmr_status = "已取消本机 FlowHMR 任务。"
        tag_animation_areas_redraw(context)
        return None

    if error or result is None:
        props.flowhmr_last_error = error or "FlowHMR 任务未返回有效结果。"
        props.flowhmr_status = "FlowHMR 处理失败，请查看下方错误详情。"
        tag_animation_areas_redraw(context)
        return None

    props.flowhmr_last_error = ""
    meta = task.metadata

    # 1. Refresh Motion Library so all exported FBXs are permanently reusable
    try:
        _refresh_library_with_export_dir(props, result.export_dir)
    except Exception:
        pass

    # 2. MULTI-PERSON SCENE ROUTE (>= 2 actors exported from aligned 3D scene!)
    if len(result.actor_exports) >= 2:
        prev_arms = [sl.target_arm for sl in props.multi_actor_slots if sl.target_arm and sl.target_arm.type == "ARMATURE"]
        if len(prev_arms) < len(result.actor_exports):
            sel_names = meta.get("selected_arm_names") or []
            for nm in sel_names:
                o = bpy.data.objects.get(nm)
                if o and o.type == "ARMATURE" and o not in prev_arms:
                    prev_arms.append(o)

        props.multi_actor_slots.clear()
        for idx, act_exp in enumerate(result.actor_exports):
            sl = props.multi_actor_slots.add()
            sl.name = f"人物 #{act_exp.person_id}"
            sl.filepath = act_exp.filepath
            sl.source_armature_index = 0
            sl.arm_spread_deg = float(props.stitch_arm_spread_deg)
            if idx < len(prev_arms):
                sl.target_arm = prev_arms[idx]
        props.multi_actor_active_index = 0

        bound_specs = [
            MultiActorSlotSpec(
                target_arm=sl.target_arm,
                filepath=bpy.path.abspath(sl.filepath),
                name=sl.name,
                arm_spread_deg=float(sl.arm_spread_deg),
                source_armature_index=int(sl.source_armature_index),
            )
            for sl in props.multi_actor_slots
            if sl.target_arm is not None and sl.target_arm.type == "ARMATURE"
        ]

        if meta.get("auto_stitch", True) and len(bound_specs) >= 2:
            try:
                mrep = retarget_multi_actor_scene(
                    context=context,
                    slots=bound_specs,
                    start_frame=int(props.multi_actor_start_frame),
                    spacing_offset_m=float(props.multi_actor_spacing_cm) / 100.0,
                    shared_scale_mode=str(props.multi_actor_scale_mode),
                    clear_existing=True,
                )
                try:
                    bpy.ops.ed.undo_push(message="FlowHMR Multi-Actor Interaction")
                except Exception:
                    pass
                msg = (
                    f"多人同场互动完成！已同步驱动 {mrep.actors_retargeted} 个角色 → 帧 {mrep.frame_start}~{mrep.frame_end} "
                    f"（最近间距 {mrep.min_actor_distance_m:.2f}m，耗时 {result.elapsed_sec}s）"
                )
                props.flowhmr_status = msg
                props.multi_actor_status = msg
            except Exception as exc:
                props.flowhmr_last_error = f"多人 FBX 已导出，但自动同场重定向失败：{exc}"
                props.flowhmr_status = "多人动作已导出至下方槽位，可检查骨架绑定后手动点击生成。"
        else:
            msg = (
                f"已导出 {len(result.actor_exports)} 人对齐动作（{result.size_kb} KB, {result.elapsed_sec}s）！"
                f"请在下方「多人同场互动」为每个人物指定目标骨架后点击“一键生成多人同场互动动画”。"
            )
            props.flowhmr_status = msg
            props.multi_actor_status = msg

        tag_animation_areas_redraw(context)
        return None

    # 3. SINGLE-PERSON ROUTE: append or replace Stitch Queue
    if not meta.get("append_to_queue", True):
        try:
            backup_queue(context, "FlowHMR替换前")
        except Exception as exc:
            props.stitch_status = f"旧队列备份失败，保留旧队列并追加新动作：{exc}"
        else:
            props.stitch_clips.clear()

    dst = props.stitch_clips.add()
    dst.name = result.clip_name
    dst.filepath = result.filepath
    dst.trim_start = 2
    dst.trim_end = 2
    dst.speed = 1.0
    dst.blend_frames = 18
    dst.blend_mode = "CROSSFADE"
    dst.align_position = True
    dst.align_yaw = True
    props.stitch_active_index = len(props.stitch_clips) - 1
    props.stitch_queue_search = ""

    if meta.get("auto_stitch", True):
        target_arm = _find_target_armature(context, meta.get("target_arm_name", ""))
        if target_arm is None:
            props.flowhmr_status = (
                f"FlowHMR 导出成功（{result.clip_name}, {result.size_kb} KB, {result.elapsed_sec}s）已加入队列，"
                f"未检测到骨架，请选中骨架后点下方“一键无缝拼接”。"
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
                bpy.ops.ed.undo_push(message="FlowHMR MCP Movie Stitch")
            except Exception:
                pass
            seams_str = f"，{len(report.seam_frames)} 个接缝" if report.seam_frames else ""
            msg = (
                f"FlowHMR 动捕并接续完成！队列共 {report.clips_stitched} 段 → "
                f"帧 {report.frame_start}~{report.frame_end}（{report.total_frames} 帧 / {report.bones_animated} 骨骼"
                f"{seams_str}，耗时 {result.elapsed_sec}s）"
            )
            props.flowhmr_status = msg
            props.stitch_status = msg
        except Exception as exc:
            props.flowhmr_last_error = f"FlowHMR FBX 已成功导出并加入队列，但自动拼接失败：{exc}"
            props.flowhmr_status = "导出成功但自动拼接出错，可在下方拼接队列手动重试。"
    else:
        props.flowhmr_status = (
            f"FlowHMR 导出成功（{result.clip_name}, {result.size_kb} KB, {result.elapsed_sec}s），"
            f"已加入下方拼接队列（共 {len(props.stitch_clips)} 段）！"
        )

    tag_animation_areas_redraw(context)
    return None


def cancel_active_flowhmr_task() -> None:
    """Cancel any active FlowHMR MCP background task and unregister its timer."""
    global _ACTIVE_FLOWHMR_TASK
    if _ACTIVE_FLOWHMR_TASK is not None:
        _ACTIVE_FLOWHMR_TASK.cancel()
        _ACTIVE_FLOWHMR_TASK = None
    try:
        if bpy.app.timers.is_registered(_poll_flowhmr_task):
            bpy.app.timers.unregister(_poll_flowhmr_task)
    except Exception:
        pass


class AI_ANIM_UL_flowhmr_jobs(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            st = item.status
            ic = "CHECKMARK" if st == "done" else ("SORTTIME" if st in {"running", "queued", "waiting_user"} else "ERROR")
            ppl = f" ({item.person_count}人)" if item.person_count > 1 else ""
            row.label(text=f"{item.name}{ppl}", icon=ic)
            if st == "done" and item.has_fbx:
                op = row.operator("ai_anim.flowhmr_export_job", text="", icon="IMPORT")
                op.job_index = index
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text=item.name)


class AI_ANIM_UL_multi_actor_slots(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            arm_lbl = item.target_arm.name if item.target_arm else "未选骨架"
            file_lbl = Path(item.filepath).stem[:14] if item.filepath else "未选动作"
            ic = "ARMATURE_DATA" if item.target_arm else "ERROR"
            row.label(text=f"[{index + 1}] {arm_lbl} ← {file_lbl}", icon=ic)
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text=item.name)


class AI_ANIM_OT_flowhmr_test(bpy.types.Operator):
    bl_idname = "ai_anim.flowhmr_test"
    bl_label = "测试 FlowHMR MCP 连接"
    bl_description = "测试本机 FlowHMR MCP 服务 (http://127.0.0.1:60551/mcp) 是否已启动并可用"

    def execute(self, context):
        prefs = get_addon_preferences(context)
        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置。")
            return {"CANCELLED"}
        props = context.scene.ai_keyframe_animator
        cfg = prefs.build_flowhmr_config(fallback_dir=props.motion_library_dir)
        ok, msg = FlowHMRClient(cfg).test_connection()
        props.flowhmr_status = msg
        props.flowhmr_last_error = "" if ok else msg
        self.report({"INFO" if ok else "ERROR"}, msg)
        return {"FINISHED" if ok else "CANCELLED"}


class AI_ANIM_OT_flowhmr_launch(bpy.types.Operator):
    bl_idname = "ai_anim.flowhmr_launch"
    bl_label = "启动本机 FlowHMR"
    bl_description = "直接启动配置的本机 FlowHMR.exe 桌面程序（启动后在顶栏 MCP 中开启服务）"

    def execute(self, context):
        prefs = get_addon_preferences(context)
        props = context.scene.ai_keyframe_animator
        exe = bpy.path.abspath(prefs.flowhmr_exe_path).strip() if prefs else ""
        if os.name != "nt":
            msg = "FlowHMR-Windows 仅支持 Windows。请使用上游网页动捕并导入 FBX，或使用已验证的兼容 MCP。"
            props.flowhmr_last_error = msg
            self.report({"WARNING"}, msg)
            return {"CANCELLED"}
        if not exe:
            root=Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"AIKeyframeAnimator"
            candidates=sorted((root/"FlowHMR").glob("**/FlowHMR.exe"))
            if candidates:exe=str(candidates[0])
        if not exe or not Path(exe).is_file():
            msg = "未找到 FlowHMR.exe，请在下方“FlowHMR MCP 设置”中指定 FlowHMR.exe 路径。"
            props.flowhmr_last_error = msg
            self.report({"WARNING"}, msg)
            return {"CANCELLED"}
        try:
            subprocess.Popen([exe], cwd=str(Path(exe).parent), close_fds=(os.name != "nt"))
            props.flowhmr_last_error = ""
            props.flowhmr_status = "已启动 FlowHMR！请在窗口顶栏点「MCP → 启动服务」（建议勾选自动开启），再点「测试 MCP」。"
            self.report({"INFO"}, props.flowhmr_status)
            return {"FINISHED"}
        except Exception as exc:
            props.flowhmr_last_error = f"启动 FlowHMR 失败：{exc}"
            self.report({"ERROR"}, props.flowhmr_last_error)
            return {"CANCELLED"}


class AI_ANIM_OT_flowhmr_refresh_jobs(bpy.types.Operator):
    bl_idname = "ai_anim.flowhmr_refresh_jobs"
    bl_label = "刷新 FlowHMR 历史任务"
    bl_description = "通过 MCP 读取本机 FlowHMR 最近的任务列表（支持单人与多人场景一键导出导入）"

    def execute(self, context):
        prefs = get_addon_preferences(context)
        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置。")
            return {"CANCELLED"}
        props = context.scene.ai_keyframe_animator
        cfg = prefs.build_flowhmr_config(fallback_dir=props.motion_library_dir)
        try:
            jobs = FlowHMRClient(cfg).list_jobs(limit=25)
        except Exception as exc:
            props.flowhmr_last_error = str(exc)
            props.flowhmr_status = "刷新 FlowHMR 任务失败，请确认 MCP 服务已启动。"
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        props.flowhmr_jobs.clear()
        done_cnt = 0
        for j in jobs:
            item = props.flowhmr_jobs.add()
            item.job_id = j.job_id
            st_cn = {
                "done": "完成",
                "running": "推理中",
                "queued": "排队中",
                "waiting_user": "待选人",
                "failed": "失败",
                "cancelled": "已取消",
            }.get(j.status, j.status)
            short_name = Path(j.video_name).stem if j.video_name else j.job_id
            item.name = f"[{st_cn}] {short_name[:24]}"
            item.status = j.status
            item.has_fbx = bool(j.has_fbx)
            item.person_count = len(j.person_ids)
            if j.status == "done":
                done_cnt += 1

        props.flowhmr_job_active_index = 0
        props.flowhmr_last_error = ""
        props.flowhmr_status = f"已拉取 {len(jobs)} 条 FlowHMR 任务（其中 {done_cnt} 条已完成可直接导入）"
        self.report({"INFO"}, props.flowhmr_status)
        return {"FINISHED"}


class AI_ANIM_OT_flowhmr_submit_video(bpy.types.Operator):
    bl_idname = "ai_anim.flowhmr_submit_video"
    bl_label = "提交视频到 FlowHMR 动捕并接续"
    bl_description = "提交本地视频给本机 FlowHMR 动捕（支持自动选主角或手动勾选 1 人/多人互动），完成后自动导出并回传 Blender"
    bl_options = {"REGISTER"}

    def execute(self, context):
        global _ACTIVE_FLOWHMR_TASK
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)

        if _ACTIVE_FLOWHMR_TASK is not None and not _ACTIVE_FLOWHMR_TASK.done:
            self.report({"WARNING"}, "已有 FlowHMR 任务正在运行，请等待或先取消。")
            return {"CANCELLED"}
        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置。")
            return {"CANCELLED"}

        vp = bpy.path.abspath(props.flowhmr_video_path).strip()
        if not vp or not Path(vp).is_file():
            self.report({"WARNING"}, "请先选择一个有效的本地视频文件（mp4 / mov / avi / mkv / webm）。")
            return {"CANCELLED"}

        selected_arms = _collect_selected_armatures(context)
        target_arm = selected_arms[0] if selected_arms else _find_target_armature(context)
        if props.flowhmr_auto_stitch and props.flowhmr_selection_policy == "automatic" and target_arm is None:
            self.report({"ERROR"}, "已开启“完成后自动拼接”，请先在 3D 视图中选中目标人物的骨架 (Armature)！")
            return {"CANCELLED"}

        cfg = prefs.build_flowhmr_config(fallback_dir=props.motion_library_dir)
        end_f = int(props.flowhmr_end_frame) if int(props.flowhmr_end_frame) > 0 else None
        policy = str(props.flowhmr_selection_policy)
        vparams = FlowHMRVideoParams(
            steps=int(props.flowhmr_steps),
            cfg_scale=1.0,
            static_camera=bool(props.flowhmr_static_camera),
            postprocess=bool(props.flowhmr_postprocess),
            correction_preset="strong",
            hamer=bool(props.flowhmr_hamer),
            start_frame=int(props.flowhmr_start_frame),
            end_frame=end_f,
            selection_policy=policy,
        )

        props.flowhmr_is_running = True
        props.flowhmr_waiting_selection = False
        props.flowhmr_candidates.clear()
        props.flowhmr_last_error = ""
        props.flowhmr_status = f"正在提交视频 `{Path(vp).name}` 到本机 FlowHMR..."

        task = AsyncFlowHMRTask(
            config=cfg,
            mode="VIDEO",
            video_path=vp,
            video_params=vparams,
            clip_label=Path(vp).stem,
            auto_select_first_person=(policy == "automatic"),
            export_all_people=True,
            metadata={
                "auto_stitch": bool(props.flowhmr_auto_stitch),
                "append_to_queue": bool(props.flowhmr_append_to_queue),
                "target_arm_name": target_arm.name if target_arm else "",
                "selected_arm_names": [a.name for a in selected_arms],
            },
        )
        _ACTIVE_FLOWHMR_TASK = task
        task.start()

        if not bpy.app.timers.is_registered(_poll_flowhmr_task):
            bpy.app.timers.register(_poll_flowhmr_task, first_interval=0.2)

        tag_animation_areas_redraw(context)
        self.report({"INFO"}, "已提交 FlowHMR 后台视频动捕，Blender 视口可正常操作...")
        return {"FINISHED"}


class AI_ANIM_OT_flowhmr_confirm_selection(bpy.types.Operator):
    bl_idname = "ai_anim.flowhmr_confirm_selection"
    bl_label = "确认选中人物并继续动捕"
    bl_description = "把勾选的 1 名或多名人物提交给 FlowHMR 继续执行动捕（选多人将自动对齐 3D 相对站位）"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        chosen = [int(c.index) for c in props.flowhmr_candidates if c.selected]
        if not chosen:
            self.report({"WARNING"}, "请至少勾选 1 位要捕捉的人物！")
            return {"CANCELLED"}

        if _ACTIVE_FLOWHMR_TASK is not None and not _ACTIVE_FLOWHMR_TASK.done:
            _ACTIVE_FLOWHMR_TASK.submit_person_selection(chosen)
            props.flowhmr_waiting_selection = False
            props.flowhmr_status = f"已提交选人 {chosen} 给本机 FlowHMR，继续推理中..."
            tag_animation_areas_redraw(context)
            self.report({"INFO"}, props.flowhmr_status)
            return {"FINISHED"}

        # Fallback: directly send to MCP if task handle was cleared
        prefs = get_addon_preferences(context)
        if prefs and props.flowhmr_waiting_job_id:
            try:
                cfg = prefs.build_flowhmr_config(fallback_dir=props.motion_library_dir)
                FlowHMRClient(cfg).select_people(props.flowhmr_waiting_job_id, chosen)
                props.flowhmr_waiting_selection = False
                props.flowhmr_status = f"已向任务 {props.flowhmr_waiting_job_id} 提交选人 {chosen}。"
                return {"FINISHED"}
            except Exception as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}

        return {"CANCELLED"}


class AI_ANIM_OT_flowhmr_preview_candidate(bpy.types.Operator):
    bl_idname = "ai_anim.flowhmr_preview_candidate"
    bl_label = "预览人物截图"
    bl_description = "在图像编辑器弹窗中查看该候选人物的识别框选截图"

    candidate_index: IntProperty(default=0)

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        target = None
        for c in props.flowhmr_candidates:
            if c.index == self.candidate_index:
                target = c
                break
        if target is None or not target.thumbnail_path or not Path(target.thumbnail_path).is_file():
            self.report({"WARNING"}, "暂未获取到该人物的缩略图，可直接在 FlowHMR 桌面窗口查看并点选。")
            return {"CANCELLED"}

        if _open_image_in_editor(context, target.thumbnail_path):
            self.report({"INFO"}, f"已打开人物 #{self.candidate_index} 截图预览。")
            return {"FINISHED"}
        self.report({"WARNING"}, f"缩略图已保存于: {target.thumbnail_path}")
        return {"FINISHED"}


class AI_ANIM_OT_flowhmr_export_job(bpy.types.Operator):
    bl_idname = "ai_anim.flowhmr_export_job"
    bl_label = "导出选中 FlowHMR 任务"
    bl_description = "将已完成的 FlowHMR 历史任务一键导出为纯净骨架 FBX（单人自动入队拼接，多人自动填入下方多人同场互动槽位）"
    bl_options = {"REGISTER"}

    job_index: IntProperty(default=-1)

    def execute(self, context):
        global _ACTIVE_FLOWHMR_TASK
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)

        if _ACTIVE_FLOWHMR_TASK is not None and not _ACTIVE_FLOWHMR_TASK.done:
            self.report({"WARNING"}, "已有 FlowHMR 任务正在运行，请等待完成。")
            return {"CANCELLED"}
        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置。")
            return {"CANCELLED"}

        idx = self.job_index if self.job_index >= 0 else props.flowhmr_job_active_index
        if idx < 0 or idx >= len(props.flowhmr_jobs):
            self.report({"WARNING"}, "请先点击“刷新任务”并选中一条已完成的 FlowHMR 任务。")
            return {"CANCELLED"}

        j_item = props.flowhmr_jobs[idx]
        if j_item.status != "done":
            self.report({"WARNING"}, f"该任务状态为 `{j_item.status}`，仅已完成的任务支持直接导出。")
            return {"CANCELLED"}

        selected_arms = _collect_selected_armatures(context)
        target_arm = selected_arms[0] if selected_arms else _find_target_armature(context)
        if props.flowhmr_auto_stitch and j_item.person_count <= 1 and target_arm is None:
            self.report({"ERROR"}, "已开启“完成后自动拼接”，请先选中目标人物骨架 (Armature)！")
            return {"CANCELLED"}

        cfg = prefs.build_flowhmr_config(fallback_dir=props.motion_library_dir)
        props.flowhmr_is_running = True
        props.flowhmr_last_error = ""
        props.flowhmr_status = f"正在从本机 FlowHMR 导出任务 {j_item.job_id}..."

        clean_label = j_item.name.split("]", 1)[-1].strip() if "]" in j_item.name else j_item.job_id
        task = AsyncFlowHMRTask(
            config=cfg,
            mode="EXPORT_JOB",
            existing_job_id=j_item.job_id,
            clip_label=clean_label,
            export_all_people=True,
            metadata={
                "auto_stitch": bool(props.flowhmr_auto_stitch),
                "append_to_queue": bool(props.flowhmr_append_to_queue),
                "target_arm_name": target_arm.name if target_arm else "",
                "selected_arm_names": [a.name for a in selected_arms],
            },
        )
        _ACTIVE_FLOWHMR_TASK = task
        task.start()

        if not bpy.app.timers.is_registered(_poll_flowhmr_task):
            bpy.app.timers.register(_poll_flowhmr_task, first_interval=0.2)

        tag_animation_areas_redraw(context)
        return {"FINISHED"}


class AI_ANIM_OT_flowhmr_cancel(bpy.types.Operator):
    bl_idname = "ai_anim.flowhmr_cancel"
    bl_label = "取消 FlowHMR 任务"
    bl_description = "中止当前等待中的 FlowHMR 动捕任务并通知本机 FlowHMR 取消推理"

    def execute(self, context):
        cancel_active_flowhmr_task()
        props = context.scene.ai_keyframe_animator
        props.flowhmr_is_running = False
        props.flowhmr_waiting_selection = False
        props.flowhmr_candidates.clear()
        props.flowhmr_status = "已取消当前 FlowHMR 任务。"
        tag_animation_areas_redraw(context)
        self.report({"INFO"}, props.flowhmr_status)
        return {"FINISHED"}


class AI_ANIM_OT_multi_actor_edit(bpy.types.Operator):
    bl_idname = "ai_anim.multi_actor_edit"
    bl_label = "编辑多人角色槽位"
    bl_description = "从 3D 视图选中的多个骨架自动建槽，或新增/删除/清空多人互动槽位"

    action: EnumProperty(
        items=[
            ("FROM_SELECTED", "从选中骨架自动建槽", ""),
            ("ADD", "新增槽位", ""),
            ("REMOVE", "删除槽位", ""),
            ("CLEAR", "清空槽位", ""),
        ],
        default="FROM_SELECTED",
    )

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        if self.action == "CLEAR":
            props.multi_actor_slots.clear()
            props.multi_actor_active_index = 0
            props.multi_actor_status = "已清空多人角色槽位。"
            return {"FINISHED"}
        if self.action == "ADD":
            sl = props.multi_actor_slots.add()
            idx = len(props.multi_actor_slots)
            sl.name = f"角色 {idx}"
            sl.source_armature_index = idx - 1
            props.multi_actor_active_index = idx - 1
            return {"FINISHED"}
        if self.action == "REMOVE":
            idx = props.multi_actor_active_index
            if 0 <= idx < len(props.multi_actor_slots):
                props.multi_actor_slots.remove(idx)
                props.multi_actor_active_index = max(0, min(idx, len(props.multi_actor_slots) - 1))
            return {"FINISHED"}

        # FROM_SELECTED: bind selected Armatures into existing or new slots!
        arms = _collect_selected_armatures(context)
        if not arms:
            self.report({"WARNING"}, "请先在 3D 视图中按住 Shift 同时选中 2 个及以上人物的骨架（或角色网格）！")
            return {"CANCELLED"}
        for idx, arm in enumerate(arms):
            if idx < len(props.multi_actor_slots):
                props.multi_actor_slots[idx].target_arm = arm
                if not props.multi_actor_slots[idx].name:
                    props.multi_actor_slots[idx].name = f"人物 #{idx}"
            else:
                sl = props.multi_actor_slots.add()
                sl.name = f"人物 #{idx}"
                sl.target_arm = arm
                sl.source_armature_index = idx
        props.multi_actor_active_index = 0
        props.multi_actor_status = f"已绑定 {len(arms)} 个角色骨架：{', '.join(a.name for a in arms)}"
        self.report({"INFO"}, props.multi_actor_status)
        return {"FINISHED"}


class AI_ANIM_OT_retarget_multi_actor(bpy.types.Operator):
    bl_idname = "ai_anim.retarget_multi_actor"
    bl_label = "一键生成多人同场互动动画"
    bl_description = "将所有已绑定的多角色动作在共享 3D 世界坐标与同步时间轴下重定向（保留拥抱/双人舞/格斗精确相对距离，并支持间距微调防穿模）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        specs: List[MultiActorSlotSpec] = []
        for sl in props.multi_actor_slots:
            if sl.target_arm is None or sl.target_arm.type != "ARMATURE":
                continue
            fp = bpy.path.abspath(sl.filepath).strip()
            if not fp:
                continue
            specs.append(
                MultiActorSlotSpec(
                    target_arm=sl.target_arm,
                    filepath=fp,
                    name=sl.name,
                    arm_spread_deg=float(sl.arm_spread_deg),
                    source_armature_index=int(sl.source_armature_index),
                )
            )

        if not specs:
            self.report({"WARNING"}, "请先在多人槽位中为每个角色指定「目标人物骨架」和「对应动作文件」！")
            return {"CANCELLED"}

        try:
            rep = retarget_multi_actor_scene(
                context=context,
                slots=specs,
                start_frame=int(props.multi_actor_start_frame),
                spacing_offset_m=float(props.multi_actor_spacing_cm) / 100.0,
                shared_scale_mode=str(props.multi_actor_scale_mode),
                clear_existing=True,
                preserve_frame_offset=True,
            )
        except Exception as exc:
            props.multi_actor_status = f"多人重定向失败：{exc}"
            self.report({"ERROR"}, props.multi_actor_status)
            return {"CANCELLED"}

        dist_note = f"，最近间距 {rep.min_actor_distance_m:.2f}m" if rep.actors_retargeted >= 2 else ""
        msg = (
            f"多人同场互动生成成功！同步驱动 {rep.actors_retargeted} 个角色 → "
            f"帧 {rep.frame_start}~{rep.frame_end}（{rep.total_frames} 帧{dist_note}）"
        )
        props.multi_actor_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}

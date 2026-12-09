"""Operators & UIList for v2.0 Seamless Motion Library, Movie Stitcher & AI Director."""


import json
from pathlib import Path
from typing import List

import bpy
from bpy.props import CollectionProperty, EnumProperty, IntProperty, StringProperty

from .llm_client import LLMClientError, call_chat_completion, extract_json_from_text
from .motion_stitcher import ClipSpec, scan_motion_library, stitch_motion_clips
from .preferences import get_addon_preferences
from .library_removal import filter_entries
from .queue_projects import backup_queue, bake_current_queue, normalize_clip


def _filter_rows(ui, items, search, numbered=False):
    search = search.strip().casefold()
    if not search:
        return [], []
    flags = []
    for i, item in enumerate(items):
        text = (item.name + " " + item.filepath).casefold()
        match = search in text or (numbered and search == str(i+1))
        flags.append(ui.bitflag_filter_item if match else 0)
    return flags, []


class AI_ANIM_UL_library_clips(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        return _filter_rows(self, getattr(data, propname), data.stitch_library_search)

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            if item.name.startswith("[HY-Motion]"):
                ic = "ARMATURE_DATA"
            elif item.priority == 0:
                ic = "ACTION"
            else:
                ic = "FILE_3D"
            row.label(text=item.name, icon=ic)
            op = row.operator("ai_anim.add_library_clip_to_queue", text="", icon="ADD")
            op.library_index = index
            row.operator_context = "INVOKE_DEFAULT"
            remove = row.operator("ai_anim.remove_library_clip", text="", icon="TRASH")
            remove.filepath = item.filepath
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text=item.name)


class AI_ANIM_UL_stitch_clips(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        return _filter_rows(self, getattr(data, propname), data.stitch_queue_search, True)

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            mode_tag = {"SMART":"智","CROSSFADE":"融","BRIDGE":"桥"}.get(item.blend_mode,"智")
            info = f"[{index + 1}] {item.name}"
            meta = f"{item.speed:.1f}x" if index == 0 else f"{mode_tag}{item.blend_frames}f·{item.speed:.1f}x"
            row.label(text=info, icon="ANIM_DATA")
            sub = row.row()
            sub.alignment = "RIGHT"
            sub.label(text=meta)
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text=f"{index + 1}. {item.name}")


class AI_ANIM_OT_scan_motion_folder(bpy.types.Operator):
    bl_idname = "ai_anim.scan_motion_folder"
    bl_label = "扫描动作库文件夹"
    bl_description = "递归扫描所选目录（如 FlowHMR 的 output/web_jobs 或 Mixamo 动作目录）中的所有 FBX/BVH 片段"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        folder = bpy.path.abspath(props.motion_library_dir).strip()
        if not folder:
            self.report({"WARNING"}, "请先选择动作库目录（例如 FlowHMR 的 output/web_jobs）。")
            return {"CANCELLED"}

        found = filter_entries(props, scan_motion_library(folder))
        props.library_clips.clear()
        for entry in found:
            item = props.library_clips.add()
            item.name = entry["name"]
            item.filepath = entry["filepath"]
            item.size_kb = float(entry["size_kb"])
            item.priority = int(entry["priority"])

        props.library_active_index = 0
        hm_cnt = sum(1 for e in found if str(e["name"]).startswith("[HY-Motion]"))
        fh_cnt = sum(1 for e in found if str(e["name"]).startswith("[FlowHMR导出]"))
        tags = []
        if hm_cnt:
            tags.append(f"{hm_cnt} 个 HY-Motion")
        if fh_cnt:
            tags.append(f"{fh_cnt} 个 FlowHMR 导出")
        extra = f"（含 {' / '.join(tags)}）" if tags else ""
        msg = f"扫描完成：发现 {len(found)} 个动作文件{extra}"
        props.stitch_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class AI_ANIM_OT_add_library_clip_to_queue(bpy.types.Operator):
    bl_idname = "ai_anim.add_library_clip_to_queue"
    bl_label = "加入拼接队列"
    bl_description = "将该动作库片段添加到电影长动作拼接队列末尾"

    library_index: IntProperty(default=-1)

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        idx = self.library_index if self.library_index >= 0 else props.library_active_index
        if idx < 0 or idx >= len(props.library_clips):
            return {"CANCELLED"}
        src = props.library_clips[idx]
        dst = props.stitch_clips.add()
        dst.name = src.name
        dst.filepath = src.filepath
        props.stitch_active_index = len(props.stitch_clips) - 1
        props.stitch_queue_search = ""
        props.stitch_status = f"已加入队列：{dst.name}（共 {len(props.stitch_clips)} 段）"
        return {"FINISHED"}


class AI_ANIM_OT_queue_all_exports(bpy.types.Operator):
    bl_idname = "ai_anim.queue_all_exports"
    bl_label = "全部推荐片段入队"
    bl_description = "将动作库中的全部推荐片段（FlowHMR 导出优先，否则全部文件）一键加入拼接队列"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        if not props.library_clips:
            self.report({"WARNING"}, "动作库为空，请先点击“扫描动作库”。")
            return {"CANCELLED"}

        exports = [it for it in props.library_clips if it.priority == 0]
        chosen = exports if exports else list(props.library_clips)
        for src in chosen:
            dst = props.stitch_clips.add()
            dst.name = src.name
            dst.filepath = src.filepath
        props.stitch_active_index = len(props.stitch_clips) - 1
        props.stitch_queue_search = ""
        props.stitch_status = f"已批量加入 {len(chosen)} 段动作到拼接队列！"
        self.report({"INFO"}, props.stitch_status)
        return {"FINISHED"}


class AI_ANIM_OT_add_clip_files(bpy.types.Operator):
    bl_idname = "ai_anim.add_clip_files"
    bl_label = "选择本地 FBX/BVH/HY-Motion 添加"
    bl_description = "打开文件浏览器，一次可多选多个 FBX、BVH 或 .hymotion.json 动作文件加入拼接队列"

    directory: StringProperty(subtype="DIR_PATH")
    files: CollectionProperty(type=bpy.types.OperatorFileListElement)
    filter_glob: StringProperty(default="*.fbx;*.bvh;*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        added = 0
        for f_elem in self.files:
            fp = str(Path(self.directory) / f_elem.name)
            if Path(fp).is_file() and not fp.lower().endswith(".aistitch.json"):
                dst = props.stitch_clips.add()
                dst.name = Path(fp).stem
                dst.filepath = fp
                added += 1
        if added:
            props.stitch_active_index = len(props.stitch_clips) - 1
            props.stitch_queue_search = ""
            props.stitch_status = f"已添加 {added} 个动作文件（队列共 {len(props.stitch_clips)} 段）"
        return {"FINISHED"}


class AI_ANIM_OT_edit_stitch_queue(bpy.types.Operator):
    bl_idname = "ai_anim.edit_stitch_queue"
    bl_label = "编辑拼接队列"
    bl_description = "上移、下移、复制、删除或清空拼接队列中的动作片段"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(
        items=[
            ("UP", "上移", ""),
            ("DOWN", "下移", ""),
            ("DUPLICATE", "复制", ""),
            ("REMOVE", "删除", ""),
            ("CLEAR", "清空", ""),
            ("FIRST", "首段", ""),
            ("LAST", "末段", ""),
            ("JUMP", "跳转到段号", ""),
        ],
        default="REMOVE",
    )

    def invoke(self, context, event):
        if self.action == "CLEAR" and context.scene.ai_keyframe_animator.stitch_clips:
            return context.window_manager.invoke_confirm(self, event)
        return self.execute(context)

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        n = len(props.stitch_clips)
        idx = props.stitch_active_index

        if self.action == "CLEAR":
            if not n:
                return {"CANCELLED"}
            try:
                backup_queue(context, "清空前备份")
            except Exception as exc:
                self.report({"ERROR"}, f"备份失败，未清空：{exc}")
                return {"CANCELLED"}
            props.stitch_clips.clear()
            props.stitch_active_index = 0
            props.stitch_queue_search = ""
            props.stitch_status = "已清空拼接队列，旧队列可在拼接工程中恢复。"
            return {"FINISHED"}

        if self.action in {"FIRST", "LAST", "JUMP"}:
            if not n:
                return {"CANCELLED"}
            props.stitch_queue_search = ""
            props.stitch_active_index = 0 if self.action == "FIRST" else n-1 if self.action == "LAST" else min(n-1,max(0,props.stitch_jump_index-1))
            return {"FINISHED"}

        if n == 0 or idx < 0 or idx >= n:
            return {"CANCELLED"}

        if self.action == "UP" and idx > 0:
            props.stitch_clips.move(idx, idx - 1)
            props.stitch_active_index = idx - 1
        elif self.action == "DOWN" and idx < n - 1:
            props.stitch_clips.move(idx, idx + 1)
            props.stitch_active_index = idx + 1
        elif self.action == "DUPLICATE":
            src = props.stitch_clips[idx]
            dst = props.stitch_clips.add()
            dst.name = src.name
            dst.filepath = src.filepath
            dst.trim_start = src.trim_start
            dst.trim_end = src.trim_end
            dst.speed = src.speed
            dst.blend_frames = src.blend_frames
            dst.blend_mode = src.blend_mode
            dst.align_position = src.align_position
            dst.align_yaw = src.align_yaw
            props.stitch_clips.move(len(props.stitch_clips) - 1, idx + 1)
            props.stitch_active_index = idx + 1
            props.stitch_queue_search = ""
        elif self.action == "REMOVE":
            props.stitch_clips.remove(idx)
            props.stitch_active_index = max(0, min(idx, len(props.stitch_clips) - 1))

        return {"FINISHED"}


class AI_ANIM_OT_stitch_clips(bpy.types.Operator):
    bl_idname = "ai_anim.stitch_clips"
    bl_label = "一键无缝拼接生成长动作"
    bl_description = "将队列中所有 FBX/BVH 动作无重复人物地重定向到当前选中骨架，自动接续位置/朝向并用 C2 曲线丝滑融合"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        target_arm = context.active_object
        if target_arm is None or target_arm.type != "ARMATURE":
            # Look for an Armature among selected objects or parent of active mesh
            for obj in context.selected_objects:
                if obj.type == "ARMATURE":
                    target_arm = obj
                    break
            if (target_arm is None or target_arm.type != "ARMATURE") and context.active_object:
                p = context.active_object.parent
                if p and p.type == "ARMATURE":
                    target_arm = p

        if target_arm is None or target_arm.type != "ARMATURE":
            self.report({"ERROR"}, "请先在 3D 视图中选中目标人物的骨架 (Armature)！")
            return {"CANCELLED"}

        if not props.stitch_clips:
            self.report({"WARNING"}, "拼接队列为空，请先从动作库或本地文件添加至少 1 段动作。")
            return {"CANCELLED"}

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
                search_frames=int(props.stitch_search_frames),
                adaptive_transition=bool(props.stitch_adaptive_transition),
                foot_lock=bool(props.stitch_foot_lock),
            )
        except Exception as exc:
            props.stitch_status = f"拼接失败：{exc}"
            self.report({"ERROR"}, props.stitch_status)
            return {"CANCELLED"}

        seams_str = f"，{len(report.seam_frames)} 个接缝" if report.seam_frames else ""
        msg = (
            f"拼接成功！共 {report.clips_stitched} 段 → 帧 {report.frame_start}~{report.frame_end} "
            f"（{report.total_frames} 帧 / {report.bones_animated} 根骨骼{seams_str}）"
        )
        if report.warnings:
            msg += " | " + "；".join(report.warnings[:4])
            for warning in report.warnings:
                print("[AI Motion Stitch]", warning)
        if not any("方案自动存档失败" in warning for warning in report.warnings):
            msg += "；方案和独立成品 Action 已自动存档。"
        else:
            msg += "；成品 Action 已保存，请手动保存方案。"
        props.stitch_status = msg
        self.report({"INFO"}, props.stitch_status)
        return {"FINISHED"}


class AI_ANIM_OT_ai_direct_clips(bpy.types.Operator):
    bl_idname = "ai_anim.ai_direct_clips"
    bl_label = "AI 导演自动排片"
    bl_description = "根据你写的电影剧情描述，让大模型自动从当前已扫描的动作库中挑选片段、排序并配置倍速与过渡帧数"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)
        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置。")
            return {"CANCELLED"}
        if not props.library_clips:
            self.report({"WARNING"}, "请先扫描动作库，再使用 AI 导演自动排片。")
            return {"CANCELLED"}
        story = (props.stitch_director_prompt or "").strip()
        if not story:
            self.report({"WARNING"}, "请先输入电影剧情/编排要求。")
            return {"CANCELLED"}

        catalog = [
            {"id": idx, "name": it.name}
            for idx, it in enumerate(props.library_clips)
        ]
        sys_prompt = (
            "You are a 3D Film Motion Director. Given a catalog of available motion capture clips "
            "and the user's cinematic story description, choose the best sequence of clips (clips may repeat), "
            "and choose smooth transition settings for each clip.\n"
            'Return ONLY strict JSON: {"summary": "简短中文排片说明", "sequence": '
            '[{"id": 0, "speed": 1.0, "blend_frames": 10, "blend_mode": "SMART", "align_position": true, "align_yaw": true}]}'
        )
        user_msg = (
            f"AVAILABLE MOTION CLIPS:\n{json.dumps(catalog, ensure_ascii=False)}\n\n"
            f"USER FILM DIRECTION:\n{story}\n\n"
            "Return ONLY valid JSON."
        )

        cfg = prefs.build_llm_config()
        try:
            content, _, _, _ = call_chat_completion(
                config=cfg,
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_msg},
                ],
                override_reasoning_effort="none",
            )
            parsed = extract_json_from_text(content)
            seq = parsed.get("sequence")
            if not isinstance(seq, list) or not seq:
                raise LLMClientError("AI 未返回有效的排片 sequence 列表。")
        except Exception as exc:
            props.stitch_status = f"AI 排片失败：{exc}"
            self.report({"ERROR"}, props.stitch_status)
            return {"CANCELLED"}

        entries = []
        try:
            for step in seq:
                if not isinstance(step, dict):
                    continue
                cid = int(step.get("id", -1))
                if cid < 0 or cid >= len(props.library_clips):
                    continue
                src = props.library_clips[cid]
                bm = str(step.get("blend_mode", "SMART")).upper()
                entries.append(normalize_clip({
                    "name": src.name, "filepath": src.filepath,
                    "speed": max(0.25, min(3.0, float(step.get("speed", 1.0)))),
                    "blend_frames": max(0, min(60, int(step.get("blend_frames", 10)))),
                    "blend_mode": bm if bm in {"SMART", "CROSSFADE", "BRIDGE"} else "SMART",
                    "align_position": bool(step.get("align_position", True)),
                    "align_yaw": bool(step.get("align_yaw", True)),
                }))
            if not entries:
                raise ValueError("AI 返回的片段编号全部无效")
            if not props.stitch_director_append:
                backup_queue(context, "AI排片替换前")
        except Exception as exc:
            self.report({"ERROR"}, f"排片未修改现有队列：{exc}")
            return {"CANCELLED"}

        if not props.stitch_director_append:
            props.stitch_clips.clear()
        first = len(props.stitch_clips)
        for entry in entries:
            dst = props.stitch_clips.add()
            for key, value in entry.items():
                setattr(dst, key, value)
        props.stitch_active_index = first
        props.stitch_queue_search = ""
        summary = str(parsed.get("summary", "")).strip()
        mode = "追加" if props.stitch_director_append else "替换（旧队列已备份）"
        props.stitch_status = f"AI排片{mode}：新增 {len(entries)} 段，队列共 {len(props.stitch_clips)} 段。{summary}"
        self.report({"INFO"}, props.stitch_status)
        return {"FINISHED"}

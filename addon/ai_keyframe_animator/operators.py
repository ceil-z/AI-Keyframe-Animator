"""Blender Operators and async timer runner for AI Keyframe Animator."""


import json
from typing import Any, Dict, List, Optional

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

from .compat import remove_keyframes_in_range, tag_animation_areas_redraw
from .context_extractor import (
    _collect_target_objects_and_bones,
    extract_scene_context,
    format_context_human_summary,
    resolve_armature_from_object,
)
from .keyframe_mapper import apply_animation_plan
from .llm_client import (
    AsyncGenerationTask,
    LLMClientError,
    extract_json_from_text,
    test_llm_connection,
    validate_and_normalize_plan,
)
from .motion_repair import (
    repair_arm_clearance,
    repair_ground_feet,
    repair_smooth_motion,
)
from .preferences import get_addon_preferences
from .presets import PROMPT_TEMPLATES


OUTPUT_JSON_TEXT_NAME = "AI_Animator_Output.json"
CONTEXT_TEXT_NAME = "AI_Animator_Context.txt"
PROMPT_TEXT_NAME = "AI_Animator_Prompt.txt"

# Module-level holder for the currently active async LLM task
_ACTIVE_TASK: Optional[AsyncGenerationTask] = None


def _get_or_create_text_block(name: str, content: Optional[str] = None):
    text = bpy.data.texts.get(name)
    if text is None:
        text = bpy.data.texts.new(name)
    if content is not None:
        text.clear()
        text.write(content)
        try:
            text.current_line_index = 0
        except Exception:
            pass
    return text


def _open_text_block_in_editor(context, text_block) -> bool:
    """Display `text_block` in an open Text Editor, or pop up a new floating Text Editor window!"""
    wm = getattr(context, "window_manager", None) or getattr(bpy.context, "window_manager", None)
    if wm is None:
        return False

    # 1. Reuse any already-open TEXT_EDITOR across all Blender windows
    for win in wm.windows:
        scr = getattr(win, "screen", None)
        if not scr:
            continue
        for area in scr.areas:
            if area.type == "TEXT_EDITOR":
                space = area.spaces.active
                space.text = text_block
                space.show_line_numbers = True
                space.show_syntax_highlight = True
                space.show_word_wrap = True
                area.tag_redraw()
                return True

    # 2. No Text Editor visible (e.g. default Layout workspace) -> pop up a dedicated floating window!
    try:
        prev_windows = set(wm.windows)
        bpy.ops.wm.window_new()
        new_wins = [w for w in wm.windows if w not in prev_windows]
        target_win = new_wins[-1] if new_wins else wm.windows[-1]
        if target_win and target_win.screen and target_win.screen.areas:
            area = target_win.screen.areas[0]
            area.type = "TEXT_EDITOR"
            space = area.spaces.active
            space.text = text_block
            space.show_line_numbers = True
            space.show_syntax_highlight = True
            space.show_word_wrap = True
            area.tag_redraw()
            return True
    except Exception:
        pass
    return False


def _load_history(props) -> List[Dict[str, str]]:
    try:
        data = json.loads(props.history_json or "[]")
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def _save_history(props, history: List[Dict[str, str]], max_messages: int = 8) -> None:
    trimmed = history[-max_messages:]
    props.history_json = json.dumps(trimmed, ensure_ascii=False)


def _get_active_prompt_text(props) -> str:
    if props.use_text_block and props.prompt_text_block is not None:
        return props.prompt_text_block.as_string().strip()
    return (props.prompt or "").strip()


def _poll_active_task() -> Optional[float]:
    """`bpy.app.timers` callback executed safely on Blender's main thread."""
    global _ACTIVE_TASK
    task = _ACTIVE_TASK
    if task is None:
        return None

    context = bpy.context
    scene = getattr(context, "scene", None)
    props = getattr(scene, "ai_keyframe_animator", None) if scene else None

    done, result, error, progress_msg = task.snapshot()

    if not done:
        if props is not None:
            props.is_running = True
            props.status_message = f"{progress_msg} ({task.elapsed}s)"
        tag_animation_areas_redraw(context)
        return 0.15

    # Task finished — clear active handle first
    _ACTIVE_TASK = None
    if props is None:
        return None

    props.is_running = False

    if task.cancel_event.is_set():
        props.status_message = "已取消本次 AI 生成请求。"
        tag_animation_areas_redraw(context)
        return None

    if error or result is None:
        props.last_error = error or "未知错误：未获得模型结果。"
        props.status_message = "生成失败，请查看下方错误详情。"
        tag_animation_areas_redraw(context)
        return None

    # Save pretty JSON to scene property and Text Editor block
    plan_json_str = json.dumps(result.plan, ensure_ascii=False, indent=2)
    props.last_plan_json = plan_json_str
    props.last_error = ""
    _get_or_create_text_block(OUTPUT_JSON_TEXT_NAME, plan_json_str)

    # Update conversation history for iterative refinement
    meta = task.metadata
    if meta.get("use_history"):
        hist = _load_history(props)
        hist.append({"role": "user", "content": meta.get("user_prompt", "")})
        compact_plan = json.dumps(result.plan, ensure_ascii=False, separators=(",", ":"))
        # Cap assistant history payload so multi-turn tokens stay lean
        if len(compact_plan) > 6000:
            compact_plan = json.dumps(
                {"summary": result.plan.get("summary", ""), "note": "plan omitted for brevity"},
                ensure_ascii=False,
            )
        hist.append({"role": "assistant", "content": compact_plan})
        _save_history(props, hist)

    all_warnings = list(result.warnings)
    usage_str = ""
    if result.usage:
        tot = result.usage.get("total_tokens")
        if tot is not None:
            usage_str = f" | Tokens: {tot}"

    if meta.get("auto_apply", True):
        try:
            report = apply_animation_plan(
                context=context,
                plan=result.plan,
                apply_mode=meta.get("apply_mode", "OVERWRITE_RANGE"),
                frame_start=int(meta.get("frame_start", 1)),
                frame_end=int(meta.get("frame_end", 48)),
                jump_to_start=bool(meta.get("jump_to_start", False)),
                protect_fk_bones=bool(meta.get("protect_fk_bones", True)),
                enable_hand_gestures=bool(meta.get("enable_hand_gestures", True)),
                body_mask=str(meta.get("body_mask", "AUTO")),
                fade_frames=int(meta.get("fade_frames", 8)),
            )
            # Push undo step AFTER mutating so Ctrl+Z reverts this pass cleanly and Ctrl+Shift+Z redoes it
            try:
                bpy.ops.ed.undo_push(message="AI Keyframe Animator")
            except Exception:
                pass
            all_warnings.extend(report.warnings)
            props.last_summary = report.summary or result.plan.get("summary", "")
            seg_info = f"（{result.segments_generated}段无缝合并）" if result.segments_generated > 1 else ""
            props.status_message = (
                f"完成{seg_info}！已写入 {report.tracks_applied} 条轨道 / {report.keyframes_inserted} 处关键帧 "
                f"({result.elapsed_sec}s{usage_str})"
            )
        except Exception as exc:
            props.last_error = f"关键帧写入失败：{exc}"
            props.status_message = "AI 已返回数据，但写入关键帧时出错（可打开 JSON 文本检查）。"
    else:
        props.last_summary = result.plan.get("summary", "")
        tb = bpy.data.texts.get(OUTPUT_JSON_TEXT_NAME)
        if tb is not None:
            _open_text_block_in_editor(context, tb)
        props.status_message = (
            f"预览就绪（未自动写入）：共 {len(result.plan.get('tracks', []))} 条轨道 "
            f"({result.elapsed_sec}s{usage_str})，已打开 JSON 供修改，确认后点“应用JSON”。"
        )

    props.last_warnings = "\n".join(all_warnings[:8])
    tag_animation_areas_redraw(context)
    return None


def cancel_active_generation() -> None:
    """Cancel any running generation task and unregister timer (also used on unregister)."""
    global _ACTIVE_TASK
    if _ACTIVE_TASK is not None:
        _ACTIVE_TASK.cancel()
        _ACTIVE_TASK = None
    try:
        if bpy.app.timers.is_registered(_poll_active_task):
            bpy.app.timers.unregister(_poll_active_task)
    except Exception:
        pass


class AI_ANIM_OT_generate(bpy.types.Operator):
    bl_idname = "ai_anim.generate"
    bl_label = "AI 骨骼局部精修 / 简单动作生成"
    bl_description = "识别选中人物骨架，执行局部细节叠加修复或生成简单骨骼动作（纯骨骼专版）"
    bl_options = {"REGISTER"}

    fresh_start: BoolProperty(
        name="全新生成",
        description="清空旧对话记忆后重新生成",
        default=False,
    )

    def execute(self, context):
        global _ACTIVE_TASK
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)

        if _ACTIVE_TASK is not None and not _ACTIVE_TASK.done:
            self.report({"WARNING"}, "已有任务正在运行，请等待完成或先点击取消。")
            return {"CANCELLED"}

        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置，请检查插件是否正确启用。")
            return {"CANCELLED"}

        prompt_text = _get_active_prompt_text(props)
        if not prompt_text:
            self.report({"WARNING"}, "请先输入骨骼修复或动作描述（或填入快捷示例）。")
            return {"CANCELLED"}

        frame_start = int(props.frame_start)
        frame_end = int(props.frame_end)
        if frame_end < frame_start:
            frame_start, frame_end = frame_end, frame_start
            props.frame_start = frame_start
            props.frame_end = frame_end

        scene_ctx = extract_scene_context(
            context=context,
            frame_start=frame_start,
            frame_end=frame_end,
            include_armature_bones_in_object_mode=props.include_armature_bones_in_object_mode,
            include_existing_keyframes=props.include_existing_keyframes,
            max_bones_per_armature=prefs.max_bones_per_armature,
            skip_minor_bones=props.skip_minor_bones,
            body_mask=props.refine_body_mask if props.skeletal_ai_mode == "REFINE_LAYER" else "AUTO",
        )

        if scene_ctx["selection_summary"]["armature_count"] == 0:
            self.report({"WARNING"}, "请先在视图中选中一个人物骨架（Armature）或已绑定骨架的角色模型！")
            return {"CANCELLED"}

        if self.fresh_start:
            props.history_json = "[]"

        config = prefs.build_llm_config()
        history = _load_history(props) if (props.use_history and not self.fresh_start) else None

        metadata = {
            "user_prompt": prompt_text,
            "task_mode": props.skeletal_ai_mode,
            "body_mask": props.refine_body_mask,
            "fade_frames": int(props.refine_fade_frames),
            "apply_mode": props.apply_mode,
            "transform_mode": props.transform_mode,
            "frame_start": frame_start,
            "frame_end": frame_end,
            "auto_apply": props.auto_apply,
            "jump_to_start": props.jump_to_start,
            "use_history": props.use_history,
            "auto_chunk_long_anim": props.auto_chunk_long_anim,
            "chunk_frame_span": int(props.chunk_frame_span),
            "protect_fk_bones": props.protect_fk_bones,
            "enable_hand_gestures": props.enable_hand_gestures,
        }

        props.is_running = True
        props.last_error = ""
        props.last_warnings = ""
        mode_tag = "局部骨骼精修" if props.skeletal_ai_mode == "REFINE_LAYER" else "简单骨骼生成"
        props.status_message = f"正在请求 {config.model} ({mode_tag}) ..."

        _ACTIVE_TASK = AsyncGenerationTask(
            config=config,
            user_prompt=prompt_text,
            scene_context=scene_ctx,
            metadata=metadata,
            history=history,
        )
        _ACTIVE_TASK.start()

        if not bpy.app.timers.is_registered(_poll_active_task):
            bpy.app.timers.register(_poll_active_task, first_interval=0.1)

        tag_animation_areas_redraw(context)
        return {"FINISHED"}


class AI_ANIM_OT_cancel(bpy.types.Operator):
    bl_idname = "ai_anim.cancel"
    bl_label = "取消生成"
    bl_description = "中止当前正在进行的 AI 请求"

    def execute(self, context):
        cancel_active_generation()
        props = context.scene.ai_keyframe_animator
        props.is_running = False
        props.status_message = "已取消 AI 生成请求。"
        tag_animation_areas_redraw(context)
        return {"FINISHED"}


class AI_ANIM_OT_apply_json(bpy.types.Operator):
    bl_idname = "ai_anim.apply_json"
    bl_label = "应用 JSON 关键帧"
    bl_description = "将文本编辑器中的 AI_Animator_Output.json（或上次生成结果）解析并写入关键帧"
    bl_options = {"REGISTER", "UNDO"}

    source: EnumProperty(
        name="数据来源",
        items=[
            ("AUTO", "优先文本块", "优先读取文本块 AI_Animator_Output.json，不存在则读取上次结果"),
            ("LAST", "上次结果", "直接应用上次缓存的 JSON"),
            ("TEXT", "文本编辑器", "从 AI_Animator_Output.json 读取"),
        ],
        default="AUTO",
    )

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        raw_text = ""

        if self.source in {"AUTO", "TEXT"}:
            tb = bpy.data.texts.get(OUTPUT_JSON_TEXT_NAME)
            if tb is not None and tb.as_string().strip():
                raw_text = tb.as_string()
        if not raw_text and self.source in {"AUTO", "LAST"}:
            raw_text = props.last_plan_json

        if not raw_text.strip():
            self.report({"WARNING"}, "暂无可应用的动画 JSON 数据，请先生成动画。")
            return {"CANCELLED"}

        try:
            parsed = extract_json_from_text(raw_text)
            plan, parse_warnings = validate_and_normalize_plan(parsed)
        except LLMClientError as exc:
            props.last_error = str(exc)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        report = apply_animation_plan(
            context=context,
            plan=plan,
            apply_mode=props.apply_mode,
            frame_start=int(props.frame_start),
            frame_end=int(props.frame_end),
            jump_to_start=bool(props.jump_to_start),
            protect_fk_bones=bool(props.protect_fk_bones),
            enable_hand_gestures=bool(props.enable_hand_gestures),
            body_mask=props.refine_body_mask,
            fade_frames=int(props.refine_fade_frames),
        )

        all_warnings = parse_warnings + report.warnings
        props.last_plan_json = json.dumps(plan, ensure_ascii=False, indent=2)
        props.last_summary = report.summary or plan.get("summary", "")
        props.last_error = ""
        props.last_warnings = "\n".join(all_warnings[:8])
        props.status_message = (
            f"已重新应用！写入 {report.tracks_applied} 条轨道 / {report.keyframes_inserted} 处关键帧"
        )
        self.report({"INFO"}, props.status_message)
        return {"FINISHED"}


class AI_ANIM_OT_open_output_json(bpy.types.Operator):
    bl_idname = "ai_anim.open_output_json"
    bl_label = "查看/编辑 JSON"
    bl_description = "将最新生成的动画 JSON 写入文本块 AI_Animator_Output.json 以便查看或微调数值"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        content = props.last_plan_json.strip()
        if not content:
            self.report({"WARNING"}, "还没有生成过动画数据。")
            return {"CANCELLED"}
        tb = _get_or_create_text_block(OUTPUT_JSON_TEXT_NAME, content)
        opened = _open_text_block_in_editor(context, tb)
        if opened:
            self.report({"INFO"}, f"已打开 `{OUTPUT_JSON_TEXT_NAME}`，修改任意帧数值后回到面板点击“应用JSON”即可生效。")
        else:
            self.report({"INFO"}, f"已更新文本块 `{OUTPUT_JSON_TEXT_NAME}`，请在文本编辑器中查看和修改。")
        return {"FINISHED"}


class AI_ANIM_OT_open_prompt_text(bpy.types.Operator):
    bl_idname = "ai_anim.open_prompt_text"
    bl_label = "新建/打开多行提示词"
    bl_description = "创建或绑定 AI_Animator_Prompt.txt 文本块，支持编写多行分镜运动描述"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        tb = bpy.data.texts.get(PROMPT_TEXT_NAME)
        if tb is None:
            initial = props.prompt.strip() or "# 在此编写详细的多行运动/分镜描述\n# 例如：\n# 第1-15帧：角色下蹲蓄力\n# 第16-30帧：向上起跳并挥手\n"
            tb = _get_or_create_text_block(PROMPT_TEXT_NAME, initial)
        props.prompt_text_block = tb
        props.use_text_block = True
        _open_text_block_in_editor(context, tb)
        self.report({"INFO"}, f"已打开提示词文本块 `{tb.name}`，可在窗口中编写多行分镜动作描述。")
        return {"FINISHED"}


class AI_ANIM_OT_inspect_context(bpy.types.Operator):
    bl_idname = "ai_anim.inspect_context"
    bl_label = "检查识别到的骨架数据"
    bl_description = "预览插件即将发送给大模型的纯骨架结构、人形求解器与区间动捕摘要"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)
        max_bones = prefs.max_bones_per_armature if prefs else 60

        ctx_data = extract_scene_context(
            context=context,
            frame_start=int(props.frame_start),
            frame_end=int(props.frame_end),
            include_armature_bones_in_object_mode=props.include_armature_bones_in_object_mode,
            include_existing_keyframes=props.include_existing_keyframes,
            max_bones_per_armature=max_bones,
            skip_minor_bones=props.skip_minor_bones,
            body_mask=props.refine_body_mask if props.skeletal_ai_mode == "REFINE_LAYER" else "AUTO",
        )

        human_summary = format_context_human_summary(ctx_data)
        full_json = json.dumps(ctx_data, ensure_ascii=False, indent=2)
        content = f"{human_summary}\n\n{'=' * 50}\nRAW JSON CONTEXT (纯骨骼专版发送数据):\n{'=' * 50}\n{full_json}\n"

        tb = _get_or_create_text_block(CONTEXT_TEXT_NAME, content)
        _open_text_block_in_editor(context, tb)

        summ = ctx_data["selection_summary"]
        self.report(
            {"INFO"},
            f"已识别 {summ['armature_count']} 套骨架 / {summ['bone_count']} 根骨骼，已打开 `{CONTEXT_TEXT_NAME}`。",
        )
        return {"FINISHED"}


class AI_ANIM_OT_test_connection(bpy.types.Operator):
    bl_idname = "ai_anim.test_connection"
    bl_label = "测试 API 连接"
    bl_description = "向当前配置的模型接口发送一次极小请求以验证连通性与 API Key"

    def execute(self, context):
        prefs = get_addon_preferences(context)
        if prefs is None:
            self.report({"ERROR"}, "无法读取插件偏好设置。")
            return {"CANCELLED"}

        cfg = prefs.build_llm_config()
        ok, msg = test_llm_connection(cfg)
        props = getattr(context.scene, "ai_keyframe_animator", None)
        if ok:
            if props:
                props.status_message = msg
                props.last_error = ""
            self.report({"INFO"}, msg)
        else:
            if props:
                props.last_error = msg
                props.status_message = "API 连接测试失败"
            self.report({"ERROR"}, msg)
        return {"FINISHED"}


class AI_ANIM_OT_sync_frame_range(bpy.types.Operator):
    bl_idname = "ai_anim.sync_frame_range"
    bl_label = "同步帧范围"
    bl_description = "快速设置起始帧与结束帧"

    mode: EnumProperty(
        name="模式",
        items=[
            ("SCENE", "场景范围", "使用场景的起始帧与结束帧"),
            ("CUR_24", "当前+24帧", "从当前帧开始往后 24 帧"),
            ("CUR_48", "当前+48帧", "从当前帧开始往后 48 帧"),
            ("CUR_96", "当前+96帧", "从当前帧开始往后 96 帧"),
        ],
        default="SCENE",
    )

    def execute(self, context):
        scene = context.scene
        props = scene.ai_keyframe_animator
        if self.mode == "SCENE":
            props.frame_start = int(scene.frame_start)
            props.frame_end = int(scene.frame_end)
        elif self.mode == "CUR_24":
            props.frame_start = int(scene.frame_current)
            props.frame_end = int(scene.frame_current) + 24
        elif self.mode == "CUR_48":
            props.frame_start = int(scene.frame_current)
            props.frame_end = int(scene.frame_current) + 48
        elif self.mode == "CUR_96":
            props.frame_start = int(scene.frame_current)
            props.frame_end = int(scene.frame_current) + 96
        return {"FINISHED"}


class AI_ANIM_OT_fill_template(bpy.types.Operator):
    bl_idname = "ai_anim.fill_template"
    bl_label = "填入示例描述"
    bl_description = "将当前选中的快捷动画模板填入输入框"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        tpl = PROMPT_TEMPLATES.get(props.prompt_template)
        if not tpl:
            return {"CANCELLED"}
        text = tpl["prompt"]
        if tpl.get("mode") in {"REFINE_LAYER", "GENERATE_SIMPLE"}:
            props.skeletal_ai_mode = tpl["mode"]
        if tpl.get("mask"):
            try:
                props.refine_body_mask = tpl["mask"]
            except Exception:
                pass
        if props.use_text_block:
            tb = props.prompt_text_block or _get_or_create_text_block(PROMPT_TEXT_NAME)
            tb.clear()
            tb.write(text)
            props.prompt_text_block = tb
        else:
            props.prompt = text
        return {"FINISHED"}


class AI_ANIM_OT_clear_history(bpy.types.Operator):
    bl_idname = "ai_anim.clear_history"
    bl_label = "清空对话记忆"
    bl_description = "清除多轮微调对话历史，下次生成将重新开始"

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        props.history_json = "[]"
        props.status_message = "已清空连续对话记忆。"
        self.report({"INFO"}, "已清空对话记忆。")
        return {"FINISHED"}


class AI_ANIM_OT_clear_range_keys(bpy.types.Operator):
    bl_idname = "ai_anim.clear_range_keys"
    bl_label = "清除范围内骨骼关键帧"
    bl_description = "清除当前选中人物骨架在目标帧范围内的关键帧（支持 Ctrl+Z 撤销）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)
        max_bones = prefs.max_bones_per_armature if prefs else 60
        f_start = min(props.frame_start, props.frame_end)
        f_end = max(props.frame_start, props.frame_end)

        arms, bones_by_arm = _collect_target_objects_and_bones(
            context,
            include_armature_bones_in_object_mode=props.include_armature_bones_in_object_mode,
            max_bones_per_armature=max_bones,
            skip_minor_bones=props.skip_minor_bones,
        )
        if not arms:
            self.report({"WARNING"}, "请先选中一个人物骨架或已绑定骨架的角色模型。")
            return {"CANCELLED"}

        removed = 0
        for arm in arms:
            if context.mode == "POSE" and arm.name in bones_by_arm:
                bone_prefixes = tuple(pb.path_from_id() for pb in bones_by_arm[arm.name])
                from .compat import get_fcurves_for_id

                paths = {fc.data_path for fc in get_fcurves_for_id(arm) if fc.data_path.startswith(bone_prefixes)}
                if paths:
                    removed += remove_keyframes_in_range(arm, f_start, f_end, data_paths=paths)
            else:
                removed += remove_keyframes_in_range(arm, f_start, f_end)

        tag_animation_areas_redraw(context)
        self.report({"INFO"}, f"已清除帧 {f_start}~{f_end} 内的 {removed} 个骨骼关键帧点。")
        return {"FINISHED"}


def _get_active_armature_for_repair(context):
    arm = resolve_armature_from_object(getattr(context, "active_object", None))
    if arm is not None:
        return arm
    for obj in getattr(context, "selected_objects", []) or []:
        arm = resolve_armature_from_object(obj)
        if arm is not None:
            return arm
    return None


class AI_ANIM_OT_repair_ground_feet(bpy.types.Operator):
    bl_idname = "ai_anim.repair_ground_feet"
    bl_label = "一键脚底贴地校正 (0消耗)"
    bl_description = "纯本地毫秒级修正选定帧区间内的轻微浮空或踩穿地面（保留真实跳跃，首尾平滑过渡，0 API 消耗）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        arm = _get_active_armature_for_repair(context)
        if arm is None:
            self.report({"WARNING"}, "请先选中一个人物骨架或已绑定骨架的角色模型。")
            return {"CANCELLED"}
        try:
            rep = repair_ground_feet(
                context=context,
                arm_obj=arm,
                frame_start=int(props.frame_start),
                frame_end=int(props.frame_end),
                fade_frames=int(props.refine_fade_frames),
            )
            props.status_message = rep.summary
            props.last_error = ""
            self.report({"INFO"}, rep.summary)
            return {"FINISHED"}
        except Exception as exc:
            props.last_error = str(exc)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class AI_ANIM_OT_repair_smooth_motion(bpy.types.Operator):
    bl_idname = "ai_anim.repair_smooth_motion"
    bl_label = "一键平滑去抖 (0消耗)"
    bl_description = "纯本地对当前遮罩部位在目标帧区间内做四元数高斯平滑，消除手腕/头部微抖（首尾零跳变，0 API 消耗）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        arm = _get_active_armature_for_repair(context)
        if arm is None:
            self.report({"WARNING"}, "请先选中一个人物骨架或已绑定骨架的角色模型。")
            return {"CANCELLED"}
        mask = props.refine_body_mask
        if mask == "AUTO":
            mask = "SELECTED_BONES" if context.mode == "POSE" else "ALL"
        sel_pb = list(getattr(context, "selected_pose_bones", []) or []) if context.mode == "POSE" else None
        try:
            rep = repair_smooth_motion(
                context=context,
                arm_obj=arm,
                frame_start=int(props.frame_start),
                frame_end=int(props.frame_end),
                body_mask=mask,
                strength=float(props.repair_smooth_strength),
                fade_frames=int(props.refine_fade_frames),
                selected_pose_bones=sel_pb,
            )
            props.status_message = rep.summary
            props.last_error = ""
            self.report({"INFO"}, rep.summary)
            return {"FINISHED"}
        except Exception as exc:
            props.last_error = str(exc)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class AI_ANIM_OT_repair_arm_clearance(bpy.types.Operator):
    bl_idname = "ai_anim.repair_arm_clearance"
    bl_label = "局部手臂防穿模 (0消耗)"
    bl_description = "纯本地在选定帧区间内局部微调左/右/双臂外展角度防止穿胸甲（首尾平滑过渡，无需重烘焙全段，0 API 消耗）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.ai_keyframe_animator
        arm = _get_active_armature_for_repair(context)
        if arm is None:
            self.report({"WARNING"}, "请先选中一个人物骨架或已绑定骨架的角色模型。")
            return {"CANCELLED"}
        try:
            rep = repair_arm_clearance(
                context=context,
                arm_obj=arm,
                frame_start=int(props.frame_start),
                frame_end=int(props.frame_end),
                delta_spread_deg=float(props.repair_arm_delta_deg),
                side=props.repair_arm_side,
                fade_frames=int(props.refine_fade_frames),
            )
            props.status_message = rep.summary
            props.last_error = ""
            self.report({"INFO"}, rep.summary)
            return {"FINISHED"}
        except Exception as exc:
            props.last_error = str(exc)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class AI_ANIM_OT_select_preset_model(bpy.types.Operator):
    bl_idname = "ai_anim.select_preset_model"
    bl_label = "切换模型"
    bl_description = "将当前模型名称快速切换为该预设模型"

    model_id: StringProperty(name="Model ID", default="")

    def execute(self, context):
        prefs = get_addon_preferences(context)
        if prefs and self.model_id:
            prefs.model_name = self.model_id
        return {"FINISHED"}


class AI_ANIM_OT_open_preferences(bpy.types.Operator):
    bl_idname = "ai_anim.open_preferences"
    bl_label = "打开插件设置"
    bl_description = "打开插件偏好设置以配置 API Key 与模型接口"

    def execute(self, context):
        bpy.ops.screen.userpref_show("INVOKE_DEFAULT")
        context.preferences.active_section = "ADDONS"
        try:
            bpy.ops.preferences.addon_show(module=__package__)
        except Exception:
            pass
        return {"FINISHED"}

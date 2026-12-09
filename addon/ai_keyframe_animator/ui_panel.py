"""Blender Sidebar UI Panels for AI Keyframe Animator.

Provides a clean Chinese UI in:
- 3D Viewport N-Panel ("AI 动画")
- Dope Sheet N-Panel ("AI 动画")
- Graph Editor N-Panel ("AI 动画")
"""

from __future__ import annotations

import json
import textwrap

import os
import bpy

from .compat import check_online_access_allowed, is_local_url
from .context_extractor import _collect_target_objects_and_bones
from .humanoid_rig import detect_humanoid_rig
from .llm_client import resolve_api_key
from .preferences import get_addon_preferences, draw_t2m_settings
from .presets import PROVIDER_PRESETS


def _draw_wrapped_text(layout, text: str, width: int = 34, icon: str = "NONE") -> None:
    """Draw multi-line wrapped text cleanly inside a narrow Blender N-panel."""
    if not text:
        return
    col = layout.column(align=True)
    first = True
    for raw_line in text.splitlines():
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        wrapped = textwrap.wrap(raw_line, width=width) or [raw_line]
        for seg in wrapped:
            col.label(text=seg, icon=icon if first else "NONE")
            first = False


def _draw_selection_badge(layout, context, props, prefs) -> None:
    """Show live feedback of detected character Armature & PoseBones (pure-skeletal v3.0)."""
    max_bones = prefs.max_bones_per_armature if prefs else 80
    arms, bones_by_arm = _collect_target_objects_and_bones(
        context,
        include_armature_bones_in_object_mode=props.include_armature_bones_in_object_mode,
        max_bones_per_armature=max_bones,
        skip_minor_bones=props.skip_minor_bones,
    )

    box = layout.box()
    header = box.row(align=True)
    header.label(text="骨骼目标识别 (纯骨骼专版)", icon="OUTLINER_OB_ARMATURE")
    header.operator("ai_anim.inspect_context", text="查看骨骼", icon="TEXT")

    if not arms:
        row = box.row()
        row.alert = True
        row.label(text="请选中人物骨架或已绑定角色模型", icon="ERROR")
        return

    bone_count = sum(len(v) for v in bones_by_arm.values())
    mode_label = "姿态模式" if context.mode == "POSE" else "物体模式"
    box.label(text=f"[{mode_label}] 已锁定: {len(arms)} 套骨架 · {bone_count} 根骨骼", icon="CHECKMARK")

    has_hum = any(detect_humanoid_rig(arm) is not None for arm in arms)
    if has_hum:
        box.label(text="人形解剖引擎: 局部叠加修复 + 防穿模 + 手势", icon="ARMATURE_DATA")

    names_preview = []
    if context.mode == "POSE" and bone_count:
        for arm_name, pbones in bones_by_arm.items():
            for pb in pbones[:4]:
                names_preview.append(f"{arm_name}:{pb.name}")
        if bone_count > 4:
            names_preview.append(f"...(+{bone_count - 4})")
    else:
        for arm in arms[:4]:
            names_preview.append(arm.name)
        if len(arms) > 4:
            names_preview.append(f"...(+{len(arms) - 4})")

    if names_preview:
        _draw_wrapped_text(box, "目标骨架: " + ", ".join(names_preview), width=36)


def _draw_main_ui(layout, context) -> None:
    scene = context.scene
    props = scene.ai_keyframe_animator
    prefs = get_addon_preferences(context)

    # 1. Live Skeletal Selection Badge
    _draw_selection_badge(layout, context, props, prefs)

    # 2. Target Frame Range & Fade Window (shared by both Local Repair & AI Refine/Gen)
    fbox = layout.box()
    fbox.label(text="目标修复 / 生成帧区间", icon="TIME")

    fr_row = fbox.row(align=True)
    fr_row.prop(props, "frame_start")
    fr_row.prop(props, "frame_end")

    sync_row = fbox.row(align=True)
    op_sc = sync_row.operator("ai_anim.sync_frame_range", text="场景范围")
    op_sc.mode = "SCENE"
    op_24 = sync_row.operator("ai_anim.sync_frame_range", text="+24帧")
    op_24.mode = "CUR_24"
    op_48 = sync_row.operator("ai_anim.sync_frame_range", text="+48帧")
    op_48.mode = "CUR_48"
    op_96 = sync_row.operator("ai_anim.sync_frame_range", text="+96帧")
    op_96.mode = "CUR_96"

    m_row = fbox.row(align=True)
    m_row.prop(props, "refine_body_mask", text="部位")
    m_row.prop(props, "refine_fade_frames", text="过渡帧")

    # 3. Zero-Cost Instant Local Detail Repair (0 API tokens, millisecond fix!)
    rbox = layout.box()
    rbox.label(text="纯本地一键细节修复 (0消耗 · 支持Ctrl+Z)", icon="MOD_SMOOTH")

    r_btn1 = rbox.row(align=True)
    r_btn1.operator("ai_anim.repair_ground_feet", text="脚底贴地校正", icon="SNAP_ON")
    r_btn1.operator("ai_anim.repair_smooth_motion", text="平滑去抖", icon="SMOOTHCURVE")
    r_btn1.prop(props, "repair_smooth_strength", text="强度")

    r_btn2 = rbox.row(align=True)
    r_btn2.prop(props, "repair_arm_side", text="")
    r_btn2.prop(props, "repair_arm_delta_deg", text="外展°")
    r_btn2.operator("ai_anim.repair_arm_clearance", text="局部防穿模", icon="CON_ROTLIMIT")

    # 4. AI Natural-Language Skeletal Detail Repair / Simple Motion Generation
    pbox = layout.box()
    pbox.prop(props, "skeletal_ai_mode", text="模式")

    prow = pbox.row(align=True)
    lbl = "局部修复指令 (保留原动捕)" if props.skeletal_ai_mode == "REFINE_LAYER" else "简单骨骼动作描述"
    prow.label(text=lbl, icon="GREASEPENCIL")
    prow.prop(props, "use_text_block", text="多行", toggle=True)

    if props.use_text_block:
        trow = pbox.row(align=True)
        trow.prop(props, "prompt_text_block", text="")
        trow.operator("ai_anim.open_prompt_text", text="", icon="ADD")
    else:
        pbox.prop(props, "prompt", text="")

    tpl_row = pbox.row(align=True)
    tpl_row.prop(props, "prompt_template", text="")
    tpl_row.operator("ai_anim.fill_template", text="填入示例", icon="IMPORT")

    if props.skeletal_ai_mode == "GENERATE_SIMPLE":
        pbox.prop(props, "apply_mode")
        chunk_row = pbox.row(align=True)
        chunk_row.prop(props, "auto_chunk_long_anim", text="长动作自动分段")
        if props.auto_chunk_long_anim:
            chunk_row.prop(props, "chunk_frame_span", text="段长")

    opt_row = pbox.row(align=True)
    opt_row.prop(props, "auto_apply")
    opt_row.prop(props, "jump_to_start")

    hist_count = 0
    try:
        hist_count = len(json.loads(props.history_json or "[]")) // 2
    except Exception:
        hist_count = 0
    hrow = pbox.row(align=True)
    hrow.prop(props, "use_history", text=f"连续微调记忆 ({hist_count}轮)")
    if hist_count > 0:
        hrow.operator("ai_anim.clear_history", text="", icon="TRASH")

    # API alerts
    if prefs:
        allowed, _ = check_online_access_allowed(prefs.base_url)
        if not allowed:
            err_row = pbox.row()
            err_row.alert = True
            err_row.label(text="请开启: 偏好设置→系统→允许在线访问", icon="ERROR")
        else:
            key = resolve_api_key(prefs.api_key, prefs.provider)
            if not key and not is_local_url(prefs.base_url):
                warn_row = pbox.row()
                warn_row.alert = True
                warn_row.label(text="请先在下方设置中填写 API Key（或切本地 Ollama）", icon="KEYINGSET")

    # 5. Primary Generate / Refine Action
    act_row = layout.row(align=True)
    act_row.scale_y = 1.55
    is_refine = props.skeletal_ai_mode == "REFINE_LAYER"
    if props.is_running:
        act_row.enabled = True
        act_row.operator("ai_anim.cancel", text="取消当前 AI 请求", icon="CANCEL")
    else:
        if hist_count > 0 and props.use_history:
            op_fresh = act_row.operator(
                "ai_anim.generate",
                text="新修一次" if is_refine else "全新生成",
                icon="FILE_NEW",
            )
            op_fresh.fresh_start = True
            op_refine = act_row.operator(
                "ai_anim.generate",
                text="继续对话精修" if is_refine else "按对话微调",
                icon="PLAY",
            )
            op_refine.fresh_start = False
        else:
            if is_refine:
                btn_text = "AI 局部叠加修复动捕" if props.auto_apply else "AI 局部修复预览 (JSON)"
            else:
                btn_text = "AI 生成简单骨骼动作" if props.auto_apply else "AI 生成预览 (JSON)"
            op_gen = act_row.operator("ai_anim.generate", text=btn_text, icon="PLAY")
            op_gen.fresh_start = False

    # 6. Status, Summary, Warnings, Error & JSON Tools
    sbox = layout.box()
    _draw_wrapped_text(
        sbox,
        props.status_message,
        width=36,
        icon="SORTTIME" if props.is_running else "INFO",
    )

    if props.last_summary:
        _draw_wrapped_text(sbox, f"结果摘要: {props.last_summary}", width=36, icon="CHECKMARK")

    if props.last_error:
        ebox = sbox.box()
        ebox.alert = True
        _draw_wrapped_text(ebox, props.last_error, width=34, icon="ERROR")

    if props.last_warnings:
        wbox = sbox.box()
        _draw_wrapped_text(wbox, props.last_warnings, width=34, icon="INFO")

    tools_row = sbox.row(align=True)
    tools_row.operator("ai_anim.open_output_json", text="查看/改JSON", icon="TEXT")
    op_apply = tools_row.operator("ai_anim.apply_json", text="应用JSON", icon="KEY_HLT")
    op_apply.source = "AUTO"
    tools_row.operator("ai_anim.clear_range_keys", text="", icon="X")

    # 7. Collapsible: Skeletal Options (pure-skeletal ONLY)
    scope_box = layout.box()
    s_hdr = scope_box.row()
    s_hdr.prop(
        props,
        "show_scope_options",
        text="骨骼识别与保护设置",
        icon="TRIA_DOWN" if props.show_scope_options else "TRIA_RIGHT",
        emboss=False,
    )
    if props.show_scope_options:
        col = scope_box.column(align=True)
        col.prop(props, "include_armature_bones_in_object_mode")
        col.prop(props, "skip_minor_bones")
        col.prop(props, "protect_fk_bones")
        col.prop(props, "enable_hand_gestures")
        col.prop(props, "include_existing_keyframes")

    # 8. Collapsible: Quick LLM Model Switcher (DeepSeek / Ollama)
    if prefs:
        mbox = layout.box()
        m_hdr = mbox.row(align=True)
        m_hdr.prop(
            props,
            "show_model_quick_config",
            text=f"AI 大模型配置 ({prefs.model_name or '未设置'})",
            icon="TRIA_DOWN" if props.show_model_quick_config else "TRIA_RIGHT",
            emboss=False,
        )
        m_hdr.operator("ai_anim.open_preferences", text="", icon="PREFERENCES")
        if props.show_model_quick_config:
            col = mbox.column(align=True)
            col.prop(prefs, "provider", text="服务商")
            col.prop(prefs, "model_name", text="模型")
            col.prop(prefs, "reasoning_effort", text="思考")
            col.prop(prefs, "base_url", text="地址")
            col.prop(prefs, "api_key", text="Key")
            col.prop(prefs, "temperature", text="随机度")

            preset = PROVIDER_PRESETS.get(prefs.provider, {})
            quick_models = preset.get("models", [])
            if quick_models:
                qrow = col.row(align=True)
                for mid, _lbl in quick_models[:3]:
                    short = mid.split("/")[-1]
                    op = qrow.operator("ai_anim.select_preset_model", text=short, depress=(prefs.model_name == mid))
                    op.model_id = mid

            col.separator()
            col.operator("ai_anim.test_connection", text="测试连接", icon="PLUGIN")


class VIEW3D_PT_ai_keyframe_animator(bpy.types.Panel):
    bl_label = "4. AI 骨骼局部精修 & 简单动作"
    bl_idname = "VIEW3D_PT_ai_keyframe_animator"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AI 动画"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context) -> None:
        _draw_main_ui(self.layout, context)


class VIEW3D_PT_ai_text_to_mocap(bpy.types.Panel):
    bl_label = "2. 文字生成动作 (Free CPU / HY-Motion)"
    bl_idname = "VIEW3D_PT_ai_text_to_mocap"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AI 动画"

    def draw(self, context) -> None:
        layout = self.layout
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)

        if prefs:
            from .free_motion import LABELS, FREE_BACKENDS
            from .t2m_client import LOCK_ALLOWED_BACKENDS
            layout.prop(prefs,"t2m_free_only",text="零云端费用锁定（文字动作）")
            layout.prop(prefs,"t2m_provider",text="当前引擎")
            if prefs.t2m_free_only and prefs.t2m_provider not in LOCK_ALLOWED_BACKENDS:
                layout.label(text="远程后端已锁定；请选择本机引擎。",icon="ERROR")
            elif prefs.t2m_free_only and prefs.t2m_provider not in FREE_BACKENDS:
                layout.label(text="本机 HY-Motion / ComfyUI · 英文直出 · 免导演 API",icon="INFO")
            elif prefs.t2m_provider not in LOCK_ALLOWED_BACKENDS:
                layout.label(text="远程服务可能收费。",icon="ERROR")
            elif prefs.t2m_provider in FREE_BACKENDS:
                layout.label(text=LABELS[prefs.t2m_provider]+" · 免导演 API",icon="INFO")
        # Mode & Prompt Input
        pbox = layout.box()
        pbox.prop(props, "t2m_mode", text="模式")
        pbox.prop(props, "t2m_prompt", text="", icon="GREASEPENCIL")

        ex_row = pbox.row(align=True)
        if prefs and prefs.t2m_provider=="FREE_PROCEDURAL":
            ex_row.operator("ai_anim.fill_t2m_example",text="走路→转身→挥手").preset_key="FREE_SEQUENCE"
            ex_row.operator("ai_anim.fill_t2m_example",text="下蹲").preset_key="SINGLE_FREE_SQUAT"
        elif prefs and prefs.t2m_provider in {"FREE_MDM","FREE_DIP"}:
            ex_row.operator("ai_anim.fill_t2m_example",text="英文抬手").preset_key="SINGLE_MDM_RAISE"
            ex_row.operator("ai_anim.fill_t2m_example",text="英文长动作").preset_key="MDM_SEQUENCE"
        else:
            ex_row.operator("ai_anim.fill_t2m_example",text="街舞+高踢+出拳").preset_key="STREET_FLARE_PUNCH"
            ex_row.operator("ai_anim.fill_t2m_example",text="拳击闪避连击").preset_key="MARTIAL_ARTS"

        # Duration / Segments / Seed / Auto-Stitch Options
        obox = layout.box()
        r1 = obox.row(align=True)
        if props.t2m_mode == "STORY_LONG":
            r1.prop(props, "t2m_max_segments")
            r1.prop(props, "t2m_clip_duration", text="参考段长(s)")
        else:
            r1.prop(props, "t2m_clip_duration", text="动作时长(秒)")
            r1.prop(props, "t2m_seed")
        if props.t2m_mode == "STORY_LONG":
            r_seed = obox.row(align=True)
            r_seed.prop(props, "t2m_seed")
            r_seed.prop(props, "stitch_arm_spread_deg", text="防穿模外展(°)")
        r2 = obox.row(align=True)
        r2.prop(props, "t2m_auto_stitch", text="生成后自动拼接")
        r2.prop(props, "t2m_append_to_queue", text="追加到队列")

        # Primary Generate / Cancel button
        act_row = layout.row(align=True)
        act_row.scale_y = 1.6
        if props.t2m_is_running:
            act_row.operator("ai_anim.t2m_cancel", text="取消文字动作生成", icon="CANCEL")
        else:
            lbl = (
                "文字生成长动作 / 分段"
                if props.t2m_mode == "STORY_LONG"
                else "生成单段骨骼动作"
            )
            act_row.operator("ai_anim.t2m_generate", text=lbl, icon="ARMATURE_DATA")

        # Status, Summary & Error Box
        sbox = layout.box()
        _draw_wrapped_text(
            sbox,
            props.t2m_status,
            width=36,
            icon="SORTTIME" if props.t2m_is_running else "INFO",
        )
        if props.t2m_last_summary:
            _draw_wrapped_text(sbox, f"导演分镜: {props.t2m_last_summary}", width=36, icon="CHECKMARK")
        if props.t2m_last_error:
            ebox = sbox.box()
            ebox.alert = True
            _draw_wrapped_text(ebox, props.t2m_last_error, width=34, icon="ERROR")

        # Collapsible HY-Motion Server & Token Quick Settings
        if prefs:
            cfg_box = layout.box()
            hdr = cfg_box.row()
            hdr.prop(
                props,
                "show_t2m_settings",
                text="动作引擎 / 免费锁定 / 后端设置",
                icon="TRIA_DOWN" if props.show_t2m_settings else "TRIA_RIGHT",
                emboss=False,
            )
            if props.show_t2m_settings:
                draw_t2m_settings(cfg_box.column(align=True),prefs)
                if prefs.t2m_provider in {"HY_MOTION_LOCAL_BRIDGE","HY_MOTION_COMFYUI"}:
                    cfg_box.operator("ai_anim.start_motion_backend",icon="PLAY")


class VIEW3D_PT_ai_flowhmr_mcp(bpy.types.Panel):
    bl_label = "1. 本机 FlowHMR 视频动捕 & 多人互动"
    bl_idname = "VIEW3D_PT_ai_flowhmr_mcp"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AI 动画"

    def draw(self, context) -> None:
        layout = self.layout
        props = context.scene.ai_keyframe_animator
        prefs = get_addon_preferences(context)

        # Top connection & quick actions bar
        top = layout.row(align=True)
        top.operator("ai_anim.flowhmr_test", text="测试 MCP", icon="PLUGIN")
        top.operator("ai_anim.flowhmr_launch", text="启动软件", icon="PLAY")
        top.operator("ai_anim.flowhmr_refresh_jobs", text="刷新任务", icon="FILE_REFRESH")

        # 1. Submit local video directly from Blender
        vbox = layout.box()
        vbox.label(text="1. 选视频一键动捕 → 自动导出并接续", icon="FILE_MOVIE")
        vbox.prop(props, "flowhmr_video_path", text="")
        vbox.prop(props, "flowhmr_selection_policy", text="选人")

        r1 = vbox.row(align=True)
        r1.prop(props, "flowhmr_static_camera")
        r1.prop(props, "flowhmr_postprocess")
        r1.prop(props, "flowhmr_hamer")

        r2 = vbox.row(align=True)
        r2.prop(props, "flowhmr_steps", text="步数")
        r2.prop(props, "flowhmr_start_frame", text="起帧")
        r2.prop(props, "flowhmr_end_frame", text="止帧")

        r3 = vbox.row(align=True)
        r3.prop(props, "flowhmr_append_to_queue")
        r3.prop(props, "flowhmr_auto_stitch")

        act_row = vbox.row(align=True)
        act_row.scale_y = 1.5
        if props.flowhmr_is_running:
            act_row.operator("ai_anim.flowhmr_cancel", text="取消 FlowHMR 动捕任务", icon="CANCEL")
        else:
            act_row.operator("ai_anim.flowhmr_submit_video", text="提交视频到 FlowHMR 动捕并接续", icon="SEQUENCE")

        # Interactive Multi-Person Candidate Picker (auto-shown when FlowHMR pauses at waiting_user!)
        if props.flowhmr_waiting_selection and len(props.flowhmr_candidates) > 0:
            pick_box = vbox.box()
            pick_box.alert = True
            pick_box.label(text=f"检测到 {len(props.flowhmr_candidates)} 位人物，请勾选 1 人或多人：", icon="COMMUNITY")
            for cand in props.flowhmr_candidates:
                crow = pick_box.row(align=True)
                crow.prop(cand, "selected", text=cand.label)
                op_pv = crow.operator("ai_anim.flowhmr_preview_candidate", text="看图", icon="IMAGE_DATA")
                op_pv.candidate_index = cand.index
            ok_row = pick_box.row()
            ok_row.scale_y = 1.35
            ok_row.operator("ai_anim.flowhmr_confirm_selection", text="确认选中人物并继续动捕", icon="CHECKMARK")

        # 2. Import existing completed FlowHMR jobs
        jbox = layout.box()
        j_hdr = jbox.row(align=True)
        j_hdr.label(text=f"2. FlowHMR 历史任务快捷导入 ({len(props.flowhmr_jobs)})", icon="TIME")
        j_hdr.operator("ai_anim.flowhmr_refresh_jobs", text="", icon="FILE_REFRESH")
        if len(props.flowhmr_jobs) > 0:
            jbox.template_list(
                "AI_ANIM_UL_flowhmr_jobs",
                "",
                props,
                "flowhmr_jobs",
                props,
                "flowhmr_job_active_index",
                rows=3,
            )
            ex_row = jbox.row(align=True)
            ex_row.enabled = not props.flowhmr_is_running
            ex_row.operator("ai_anim.flowhmr_export_job", text="导出选中任务（单人拼接 / 多人同场）", icon="IMPORT")
        else:
            jbox.label(text="点击“刷新任务”可一键导入 FlowHMR 中已跑完的单人/多人动作", icon="INFO")

        # 3. Multi-Actor Shared-World Interaction Retargeter (Hugs / Duets / Combat!)
        mbox = layout.box()
        m_hdr = mbox.row(align=True)
        m_hdr.label(text=f"3. 多人同场互动 (拥抱/双人舞 · {len(props.multi_actor_slots)}人)", icon="COMMUNITY")
        op_from_sel = m_hdr.operator("ai_anim.multi_actor_edit", text="绑定选中骨架", icon="ARMATURE_DATA")
        op_from_sel.action = "FROM_SELECTED"

        m_list_row = mbox.row()
        m_list_row.template_list(
            "AI_ANIM_UL_multi_actor_slots",
            "",
            props,
            "multi_actor_slots",
            props,
            "multi_actor_active_index",
            rows=3,
        )
        m_ctrl = m_list_row.column(align=True)
        op_ma = m_ctrl.operator("ai_anim.multi_actor_edit", text="", icon="ADD")
        op_ma.action = "ADD"
        op_mr = m_ctrl.operator("ai_anim.multi_actor_edit", text="", icon="REMOVE")
        op_mr.action = "REMOVE"
        op_mc = m_ctrl.operator("ai_anim.multi_actor_edit", text="", icon="TRASH")
        op_mc.action = "CLEAR"

        if 0 <= props.multi_actor_active_index < len(props.multi_actor_slots):
            sl = props.multi_actor_slots[props.multi_actor_active_index]
            sdet = mbox.box()
            sdet.prop(sl, "target_arm", text="角色骨架")
            sdet.prop(sl, "filepath", text="动作文件")
            sr = sdet.row(align=True)
            sr.prop(sl, "arm_spread_deg")
            sr.prop(sl, "source_armature_index", text="骨架序号")

        mg1 = mbox.row(align=True)
        mg1.prop(props, "multi_actor_spacing_cm")
        mg1.prop(props, "multi_actor_start_frame")
        mbox.prop(props, "multi_actor_scale_mode", text="缩放")

        mrun = mbox.row()
        mrun.scale_y = 1.45
        mrun.operator("ai_anim.retarget_multi_actor", text="一键生成多人同场互动动画", icon="COMMUNITY")
        if props.multi_actor_status:
            _draw_wrapped_text(mbox, props.multi_actor_status, width=36, icon="INFO")

        # Status & Error
        sbox = layout.box()
        _draw_wrapped_text(
            sbox,
            props.flowhmr_status,
            width=36,
            icon="SORTTIME" if props.flowhmr_is_running else "INFO",
        )
        if props.flowhmr_last_error:
            ebox = sbox.box()
            ebox.alert = True
            _draw_wrapped_text(ebox, props.flowhmr_last_error, width=34, icon="ERROR")

        # Collapsible MCP Settings
        if prefs:
            cbox = layout.box()
            hdr = cbox.row()
            hdr.prop(
                props,
                "show_flowhmr_settings",
                text="FlowHMR MCP 地址与导出设置",
                icon="TRIA_DOWN" if props.show_flowhmr_settings else "TRIA_RIGHT",
                emboss=False,
            )
            if props.show_flowhmr_settings:
                col = cbox.column(align=True)
                col.prop(prefs, "flowhmr_mcp_url", text="地址")
                col.prop(prefs, "flowhmr_mcp_token", text="令牌")
                col.prop(prefs, "flowhmr_fbx_profile", text="骨骼")
                col.prop(prefs, "flowhmr_export_dir", text="导出库")
                if os.name=="nt":
                    col.prop(prefs, "flowhmr_exe_path", text="程序")
                else:
                    col.label(text="非 Windows：使用上游网页或 FBX 导入")


class VIEW3D_PT_ai_motion_stitcher(bpy.types.Panel):
    bl_label = "3. 电影长动作无缝拼接 (动作库/队列)"
    bl_idname = "VIEW3D_PT_ai_motion_stitcher"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AI 动画"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context) -> None:
        layout = self.layout
        props = context.scene.ai_keyframe_animator

        # 1. Collapsible motion library, searchable without altering source order.
        lbox = layout.box()
        hdr = lbox.row(align=True)
        hdr.prop(props, "stitch_show_library", text=f"1. 动捕素材库 ({len(props.library_clips)} 个)",
                 icon="TRIA_DOWN" if props.stitch_show_library else "TRIA_RIGHT", emboss=False)
        if props.stitch_show_library:
            lbox.label(text="FlowHMR / Mixamo / HY-Motion", icon="FILE_FOLDER")
            row = lbox.row(align=True)
            row.prop(props, "motion_library_dir", text="")
            row.operator("ai_anim.scan_motion_folder", text="扫描", icon="FILE_REFRESH")
            if len(props.library_clips) > 0:
                row = lbox.row(align=True)
                row.prop(props, "stitch_library_search", text="", icon="VIEWZOOM")
                row.prop(props, "stitch_library_rows", text="行数")
                lbox.template_list("AI_ANIM_UL_library_clips", "", props, "library_clips",
                                   props, "library_active_index",
                                   rows=min(props.stitch_library_rows,max(3,len(props.library_clips))),
                                   maxrows=40)
                remove_row = lbox.row(align=True)
                remove_row.operator_context = "INVOKE_DEFAULT"
                remove_row.operator("ai_anim.remove_library_clip", text="删除选中素材", icon="TRASH").filepath = ""
                b_row = lbox.row(align=True)
                b_row.operator("ai_anim.queue_all_exports", text="全部推荐片段入队", icon="IMPORT")
                b_row.operator("ai_anim.add_clip_files", text="手动选文件", icon="FILE_NEW")
                d_row = lbox.row(align=True)
                d_row.prop(props, "stitch_director_prompt", text="")
                d_row.operator("ai_anim.ai_direct_clips", text="AI排片", icon="SHADERFX")
                lbox.prop(props, "stitch_director_append", text="AI排片追加到现有队列")
            else:
                lbox.operator("ai_anim.add_clip_files", text="直接选择本地动作文件", icon="FILE_NEW")
            if len(props.library_removed):
                removed = lbox.box()
                hdr = removed.row(align=True)
                hdr.prop(props, "library_show_removed",
                         text=f"已移除 / 回收站 ({len(props.library_removed)})",
                         icon="TRIA_DOWN" if props.library_show_removed else "TRIA_RIGHT", emboss=False)
                if props.library_show_removed:
                    removed.template_list("AI_ANIM_UL_removed_library_clips", "", props,
                                          "library_removed", props, "library_removed_index",
                                          rows=3, maxrows=10)
                    removed.operator("ai_anim.restore_library_clip", text="恢复选中素材", icon="LOOP_BACK")
                    if 0 <= props.library_removed_index < len(props.library_removed):
                        rec = props.library_removed[props.library_removed_index]
                        _draw_wrapped_text(removed, "原路径: "+rec.filepath, width=34)
                        if rec.recycled_path:
                            _draw_wrapped_text(removed, "回收站: "+rec.recycled_path, width=34)
                    removed.label(text="保存 .blend 保留恢复记录", icon="INFO")

        # 2. Unlimited collection; displayed row count is not the clip count.
        qbox = layout.box()
        n = len(props.stitch_clips)
        q_hdr = qbox.row(align=True)
        q_hdr.prop(props, "stitch_show_queue", text=f"2. 长动作拼接队列 ({n} 段)",
                   icon="TRIA_DOWN" if props.stitch_show_queue else "TRIA_RIGHT", emboss=False)
        q_hdr.operator("ai_anim.add_clip_files", text="", icon="ADD")
        if props.stitch_show_queue:
            r = qbox.row(align=True)
            r.prop(props, "stitch_queue_search", text="", icon="VIEWZOOM")
            r.prop(props, "stitch_queue_rows", text="行数")
            row = qbox.row()
            row.template_list("AI_ANIM_UL_stitch_clips", "", props, "stitch_clips",
                              props, "stitch_active_index",
                              rows=min(props.stitch_queue_rows,max(3,n)), maxrows=60)
            ctrl = row.column(align=True)
            for command, ic in (("UP","TRIA_UP"),("DOWN","TRIA_DOWN"),("DUPLICATE","DUPLICATE"),
                                ("REMOVE","REMOVE"),("CLEAR","TRASH")):
                op = ctrl.operator("ai_anim.edit_stitch_queue", text="", icon=ic)
                op.action = command

            if n:
                qbox.label(text=f"当前第 {min(n,props.stitch_active_index+1)} / {n} 段（滚动查看全部）")
                nav = qbox.row(align=True)
                nav.operator("ai_anim.edit_stitch_queue", text="首段", icon="REW").action = "FIRST"
                nav.prop(props, "stitch_jump_index", text="")
                nav.operator("ai_anim.edit_stitch_queue", text="跳转").action = "JUMP"
                nav.operator("ai_anim.edit_stitch_queue", text="末段", icon="FF").action = "LAST"
            if 0 <= props.stitch_active_index < n:
                item = props.stitch_clips[props.stitch_active_index]
                cbox = qbox.box()
                cbox.prop(item, "name", text="名称")
                cbox.prop(item, "filepath", text="素材路径")
                r1 = cbox.row(align=True)
                r1.prop(item, "trim_start", text="裁头")
                r1.prop(item, "trim_end", text="裁尾")
                r1.prop(item, "speed", text="倍速")
                r2 = cbox.row(align=True)
                r2.prop(item, "blend_mode", text="")
                r2.prop(item, "blend_frames", text="过渡帧")
                r3 = cbox.row(align=True)
                r3.prop(item, "align_position")
                r3.prop(item, "align_yaw")

        # 3. Editable projects are stored independently from baked Actions.
        pbox = layout.box()
        p_hdr = pbox.row(align=True)
        p_hdr.prop(props, "stitch_show_projects", text=f"3. 拼接工程 ({len(props.stitch_recipes)} 份)",
                   icon="TRIA_DOWN" if props.stitch_show_projects else "TRIA_RIGHT", emboss=False)
        if props.stitch_show_projects:
            r = pbox.row(align=True)
            r.prop(props, "stitch_recipe_name", text="名称")
            r.operator("ai_anim.save_stitch_recipe", text="保存方案", icon="FILE_TICK")
            if props.stitch_recipes:
                pbox.template_list("AI_ANIM_UL_stitch_recipes", "", props, "stitch_recipes",
                                   props, "stitch_recipe_index", rows=3, maxrows=10)
                rr = pbox.row(align=True)
                rr.operator("ai_anim.restore_stitch_recipe", text="恢复编辑", icon="FILE_REFRESH")
                rr.operator("ai_anim.delete_stitch_recipe", text="", icon="TRASH")
                if 0 <= props.stitch_recipe_index < len(props.stitch_recipes):
                    rec = props.stitch_recipes[props.stitch_recipe_index]
                    if rec.action_name:
                        _draw_wrapped_text(pbox, "成品 Action: "+rec.action_name, width=34, icon="ACTION")
            r = pbox.row(align=True)
            r.operator("ai_anim.export_stitch_recipe", text="导出方案", icon="EXPORT")
            r.operator("ai_anim.import_stitch_recipe", text="导入方案", icon="IMPORT")
            pbox.label(text="生成自动存档；保存 .blend 后永久保留", icon="INFO")

        # 3. Global Stitch Options & Primary Execute Button
        gbox = layout.box()
        gbox.label(text="4. 接续与防穿模设置", icon="SETTINGS")
        gr1 = gbox.row(align=True)
        gr1.prop(props, "stitch_start_frame")
        gr1.prop(props, "stitch_arm_spread_deg")
        gr2 = gbox.row(align=True)
        gr2.prop(props, "stitch_auto_ground_seams")
        gr2.prop(props, "stitch_keep_current_pos")
        gr3 = gbox.row(align=True)
        gr3.prop(props, "stitch_search_frames")
        gr3.prop(props, "stitch_adaptive_transition")
        gbox.prop(props, "stitch_foot_lock")

        run_row = layout.row()
        run_row.scale_y = 1.6
        run_row.operator("ai_anim.stitch_clips", text="生成长动作并自动存档", icon="SEQUENCE")

        if props.stitch_status:
            sbox = layout.box()
            _draw_wrapped_text(sbox, props.stitch_status, width=36, icon="INFO")


class DOPESHEET_PT_ai_keyframe_animator(bpy.types.Panel):
    bl_label = "AI 骨骼局部精修 & 简单动作"
    bl_idname = "DOPESHEET_PT_ai_keyframe_animator"
    bl_space_type = "DOPESHEET_EDITOR"
    bl_region_type = "UI"
    bl_category = "AI 动画"

    def draw(self, context) -> None:
        _draw_main_ui(self.layout, context)


class GRAPH_PT_ai_keyframe_animator(bpy.types.Panel):
    bl_label = "AI 骨骼局部精修 & 简单动作"
    bl_idname = "GRAPH_PT_ai_keyframe_animator"
    bl_space_type = "GRAPH_EDITOR"
    bl_region_type = "UI"
    bl_category = "AI 动画"

    def draw(self, context) -> None:
        _draw_main_ui(self.layout, context)

"""AI Keyframe Animator — Pure-Skeletal Character Motion Studio (v3.0).

Focused 100% on skeletal character animation (no camera/light/shape-key/generic-object bloat):
1. FlowHMR Local Video Mocap (MCP) with interactive single/multi-person selection & shared-world
   multi-actor interaction retargeting (hugs, duets, combat + armor clearance spacing).
2. HY-Motion 1.0 Cloud/Local Text-to-Mocap + DeepSeek AI Story Director auto-splitting.
3. Seamless Multi-Clip Motion Library & Movie Stitcher (cross-rig T/A-pose calibration, root
   XY+Yaw chaining, C2 quintic smoothstep crossfade/bridge blending).
4. Pure-Skeletal Detail Repair & Simple Motion Generator:
   - Zero-cost local instant repair (Foot Grounding, Quaternion De-Jitter, Local Arm Clearance).
   - Non-destructive Masked AI Layer Refinement (`bone_layer_refine`) on top of existing mocap.
   - Simple skeletal motion generation (`humanoid_pose` / `pose_bone`).
"""

from __future__ import annotations

bl_info = {
    "name": "AI Keyframe Animator",
    "author": "AI Keyframe Animator Contributors",
    "version": (4, 2, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar > AI 动画",
    "description": "Video/text motion, motion stitching and rigid prop interaction",
    "category": "Animation",
}

try:
    import bpy
    from bpy.props import PointerProperty
except ImportError:
    bpy = None
    PointerProperty = None


if bpy is not None:
    from .flowhmr_operators import (
        AI_ANIM_OT_flowhmr_cancel,
        AI_ANIM_OT_flowhmr_confirm_selection,
        AI_ANIM_OT_flowhmr_export_job,
        AI_ANIM_OT_flowhmr_launch,
        AI_ANIM_OT_flowhmr_preview_candidate,
        AI_ANIM_OT_flowhmr_refresh_jobs,
        AI_ANIM_OT_flowhmr_submit_video,
        AI_ANIM_OT_flowhmr_test,
        AI_ANIM_OT_multi_actor_edit,
        AI_ANIM_OT_retarget_multi_actor,
        AI_ANIM_UL_flowhmr_jobs,
        AI_ANIM_UL_multi_actor_slots,
        cancel_active_flowhmr_task,
    )
    from .operators import (
        AI_ANIM_OT_apply_json,
        AI_ANIM_OT_cancel,
        AI_ANIM_OT_clear_history,
        AI_ANIM_OT_clear_range_keys,
        AI_ANIM_OT_fill_template,
        AI_ANIM_OT_generate,
        AI_ANIM_OT_inspect_context,
        AI_ANIM_OT_open_output_json,
        AI_ANIM_OT_open_preferences,
        AI_ANIM_OT_open_prompt_text,
        AI_ANIM_OT_repair_arm_clearance,
        AI_ANIM_OT_repair_ground_feet,
        AI_ANIM_OT_repair_smooth_motion,
        AI_ANIM_OT_select_preset_model,
        AI_ANIM_OT_sync_frame_range,
        AI_ANIM_OT_test_connection,
        cancel_active_generation,
    )
    from .preferences import AIKeyframeAnimatorPreferences
    from .properties import (
        AIAnimFlowHMRCandidateItem,
        AIAnimFlowHMRJobItem,
        AIAnimLibraryClipItem,
        AIAnimRemovedLibraryClipItem,
        AIAnimMultiActorSlotItem,
        AIAnimStitchClipItem,
        AIAnimStitchRecipeItem,
        AIKeyframeAnimatorSceneProps,
    )
    from .stitch_operators import (
        AI_ANIM_OT_add_clip_files,
        AI_ANIM_OT_add_library_clip_to_queue,
        AI_ANIM_OT_ai_direct_clips,
        AI_ANIM_OT_edit_stitch_queue,
        AI_ANIM_OT_queue_all_exports,
        AI_ANIM_OT_scan_motion_folder,
        AI_ANIM_OT_stitch_clips,
        AI_ANIM_UL_library_clips,
        AI_ANIM_UL_stitch_clips,
    )
    from .library_removal_operators import (
        AI_ANIM_OT_remove_library_clip,
        AI_ANIM_OT_restore_library_clip,
        AI_ANIM_UL_removed_library_clips,
    )
    from .queue_project_operators import (
        AI_ANIM_UL_stitch_recipes,
        AI_ANIM_OT_save_stitch_recipe,
        AI_ANIM_OT_restore_stitch_recipe,
        AI_ANIM_OT_delete_stitch_recipe,
        AI_ANIM_OT_export_stitch_recipe,
        AI_ANIM_OT_import_stitch_recipe,
    )
    from .t2m_operators import (
        AI_ANIM_OT_fill_t2m_example,
        AI_ANIM_OT_t2m_cancel,
        AI_ANIM_OT_t2m_generate,
        AI_ANIM_OT_test_t2m_connection,
        cancel_active_t2m_generation,
    )
    from .ui_panel import (
        DOPESHEET_PT_ai_keyframe_animator,
        GRAPH_PT_ai_keyframe_animator,
        VIEW3D_PT_ai_flowhmr_mcp,
        VIEW3D_PT_ai_keyframe_animator,
        VIEW3D_PT_ai_motion_stitcher,
        VIEW3D_PT_ai_text_to_mocap,
    )

    from . import prop_studio, backend_center

    CLASSES = (
        AIKeyframeAnimatorPreferences,
        AIAnimLibraryClipItem,
        AIAnimRemovedLibraryClipItem,
        AIAnimFlowHMRJobItem,
        AIAnimFlowHMRCandidateItem,
        AIAnimMultiActorSlotItem,
        AIAnimStitchClipItem,
        AIAnimStitchRecipeItem,
        AIKeyframeAnimatorSceneProps,
        AI_ANIM_UL_library_clips,
        AI_ANIM_UL_removed_library_clips,
        AI_ANIM_UL_stitch_clips,
        AI_ANIM_UL_stitch_recipes,
        AI_ANIM_UL_flowhmr_jobs,
        AI_ANIM_UL_multi_actor_slots,
        AI_ANIM_OT_generate,
        AI_ANIM_OT_cancel,
        AI_ANIM_OT_apply_json,
        AI_ANIM_OT_open_output_json,
        AI_ANIM_OT_open_prompt_text,
        AI_ANIM_OT_inspect_context,
        AI_ANIM_OT_test_connection,
        AI_ANIM_OT_sync_frame_range,
        AI_ANIM_OT_fill_template,
        AI_ANIM_OT_clear_history,
        AI_ANIM_OT_clear_range_keys,
        AI_ANIM_OT_repair_ground_feet,
        AI_ANIM_OT_repair_smooth_motion,
        AI_ANIM_OT_repair_arm_clearance,
        AI_ANIM_OT_select_preset_model,
        AI_ANIM_OT_open_preferences,
        AI_ANIM_OT_scan_motion_folder,
        AI_ANIM_OT_remove_library_clip,
        AI_ANIM_OT_restore_library_clip,
        AI_ANIM_OT_add_library_clip_to_queue,
        AI_ANIM_OT_queue_all_exports,
        AI_ANIM_OT_add_clip_files,
        AI_ANIM_OT_edit_stitch_queue,
        AI_ANIM_OT_stitch_clips,
        AI_ANIM_OT_save_stitch_recipe,
        AI_ANIM_OT_restore_stitch_recipe,
        AI_ANIM_OT_delete_stitch_recipe,
        AI_ANIM_OT_export_stitch_recipe,
        AI_ANIM_OT_import_stitch_recipe,
        AI_ANIM_OT_ai_direct_clips,
        AI_ANIM_OT_t2m_generate,
        AI_ANIM_OT_t2m_cancel,
        AI_ANIM_OT_test_t2m_connection,
        AI_ANIM_OT_fill_t2m_example,
        AI_ANIM_OT_flowhmr_test,
        AI_ANIM_OT_flowhmr_launch,
        AI_ANIM_OT_flowhmr_refresh_jobs,
        AI_ANIM_OT_flowhmr_submit_video,
        AI_ANIM_OT_flowhmr_confirm_selection,
        AI_ANIM_OT_flowhmr_preview_candidate,
        AI_ANIM_OT_flowhmr_export_job,
        AI_ANIM_OT_flowhmr_cancel,
        AI_ANIM_OT_multi_actor_edit,
        AI_ANIM_OT_retarget_multi_actor,
        VIEW3D_PT_ai_flowhmr_mcp,
        VIEW3D_PT_ai_text_to_mocap,
        VIEW3D_PT_ai_motion_stitcher,
        VIEW3D_PT_ai_keyframe_animator,
        DOPESHEET_PT_ai_keyframe_animator,
        GRAPH_PT_ai_keyframe_animator,
    )
else:
    CLASSES = ()


def register() -> None:
    if bpy is None:
        return
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.ai_keyframe_animator = PointerProperty(type=AIKeyframeAnimatorSceneProps)
    prop_studio.register()
    backend_center.register()


def unregister() -> None:
    if bpy is None:
        return
    backend_center.unregister()
    prop_studio.unregister()
    cancel_active_generation()
    cancel_active_t2m_generation()
    cancel_active_flowhmr_task()
    if hasattr(bpy.types.Scene, "ai_keyframe_animator"):
        del bpy.types.Scene.ai_keyframe_animator
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass

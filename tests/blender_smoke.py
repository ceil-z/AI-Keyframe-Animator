"""Headless Blender registration and actual object Action smoke test (no model inference)."""
import bpy, sys, importlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"addon"))
module=importlib.import_module("ai_keyframe_animator")
module.register()
try:
    assert hasattr(bpy.types.Scene,"ai_keyframe_animator")
    assert not hasattr(bpy.types.Scene,"ai_prop_studio")
    scene=bpy.context.scene
    assert scene.ai_keyframe_animator.bl_rna.properties.get("frame_start")
    for name in ("library_removed","stitch_recipes","stitch_show_queue","stitch_search_frames","stitch_foot_lock"):
        assert scene.ai_keyframe_animator.bl_rna.properties.get(name),name
    clip=scene.ai_keyframe_animator.stitch_clips.add()
    assert clip.blend_mode=="SMART" and clip.trim_start==0 and clip.trim_end==0
    for panel in ("VIEW3D_PT_ai_backend_center","VIEW3D_PT_ai_text_to_mocap","VIEW3D_PT_ai_flowhmr_mcp","VIEW3D_PT_ai_motion_stitcher","VIEW3D_PT_ai_keyframe_animator"):
        assert hasattr(bpy.types,panel),panel
    compat=importlib.import_module("ai_keyframe_animator.compat")
    obj=bpy.data.objects.new("CI Motion Target",None);scene.collection.objects.link(obj)
    obj.location=(0,0,0);obj.keyframe_insert("location",frame=1)
    obj.location=(2,0,0);obj.keyframe_insert("location",frame=10)
    assert len(compat.get_fcurves_for_id(obj))>=3
    scene.frame_set(10)
    assert abs(obj.location.x-2)<1e-5
    print("PASS Blender",bpy.app.version_string,"RNA registration + Action bake")
finally:module.unregister()

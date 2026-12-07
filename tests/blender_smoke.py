"""Headless Blender registration and actual object Action smoke test (no model inference)."""
import bpy, sys, importlib
from pathlib import Path
from mathutils import Matrix
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"addon"))
module=importlib.import_module("ai_keyframe_animator")
module.register()
try:
    assert hasattr(bpy.types.Scene,"ai_keyframe_animator")
    assert hasattr(bpy.types.Scene,"ai_prop_studio")
    scene=bpy.context.scene
    settings=scene.ai_prop_studio
    assert hasattr(settings,"role_text") and hasattr(settings,"dribble_floor_mode")
    assert settings.bl_rna.properties.get("prop")
    assert scene.ai_keyframe_animator.bl_rna.properties.get("frame_start")
    prop=importlib.import_module("ai_keyframe_animator.prop_studio")
    compat=importlib.import_module("ai_keyframe_animator.compat")
    obj=bpy.data.objects.new("CI Prop",None);scene.collection.objects.link(obj)
    m1=Matrix.Translation((0,0,0));m2=Matrix.Translation((2,0,0))
    ac=prop.key_transforms(obj,[(1,m1,0.),(10,m2,0.)],"CI rigid prop action")
    assert ac == obj.animation_data.action
    assert len(compat.get_fcurves_for_id(obj))>=3
    scene.frame_set(10)
    assert abs(obj.location.x-2)<1e-5
    print("PASS Blender",bpy.app.version_string,"RNA registration + Action bake")
finally:module.unregister()

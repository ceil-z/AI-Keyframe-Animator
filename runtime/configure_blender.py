import bpy, sys, importlib
from pathlib import Path
if "--" not in sys.argv:raise RuntimeError("Missing setup command")
addons=[n for n in bpy.context.preferences.addons.keys() if n.endswith(".ai_keyframe_animator") or n=="ai_keyframe_animator"]
if len(addons)!=1:raise RuntimeError("Expected exactly one enabled AI Keyframe Animator extension")
m=importlib.import_module(addons[0]+".backend_center")
m.apply_setup(bpy.context.preferences.addons[addons[0]].preferences,m.read_setup())
assert hasattr(bpy.types.Scene,"ai_prop_studio"),"Prop registration failed"
assert hasattr(bpy.types.Scene,"ai_keyframe_animator"),"Core registration failed"
bpy.ops.wm.save_userpref()
print("AI Animator profile applied. No API keys were modified.")

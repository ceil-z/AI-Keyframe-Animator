"""Install the legacy archive using the selected Blender's own Python API."""
import bpy, sys
from pathlib import Path
if not ( (3,6,0) <= tuple(bpy.app.version) < (4,2,0) ):
    raise RuntimeError("Legacy archive is intended for Blender 3.6 through 4.1")
path=Path(sys.argv[sys.argv.index("--")+1]).resolve()
if not path.is_file():raise FileNotFoundError(path)
assert "FINISHED" in bpy.ops.preferences.addon_install(filepath=str(path),overwrite=True)
assert "FINISHED" in bpy.ops.preferences.addon_enable(module="ai_keyframe_animator")
assert hasattr(bpy.types.Scene,"ai_prop_studio"),"Prop module registration failed"
assert hasattr(bpy.types.Scene,"ai_keyframe_animator"),"Core module registration failed"
bpy.ops.wm.save_userpref()
print("Legacy addon installed; configure backend separately.")

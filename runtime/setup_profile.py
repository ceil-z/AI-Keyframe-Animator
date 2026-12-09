"""Run in Blender's bundled Python or a normal Python 3.10+ interpreter."""
import json, os, sys
from pathlib import Path
def root():
    if sys.platform=="darwin":return Path.home()/"Library"/"Application Support"/"AIKeyframeAnimator"
    if os.name=="nt":return Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"AIKeyframeAnimator"
    return Path(os.environ.get("XDG_CONFIG_HOME",str(Path.home()/".config")))/"AIKeyframeAnimator"
DEFAULT={"profile":"Free-CPU","backend":"FREE_PROCEDURAL","base_url":"","model":"HY-Motion-1.0-Lite","gguf":"Qwen3-8B-Q4_K_M.gguf"}
ALLOWED={"profile","backend","base_url","model","gguf","blender","python","hy_repo","comfy_root","device","flow_exe","data_root","flow_release","comfy_release","cpu_python","cpu_repo","cpu_mdm_model","cpu_dip_model"}
def update(pairs):
    d=DEFAULT.copy();path=root()/"setup.json"
    if path.exists():
        saved=json.loads(path.read_text(encoding="utf-8-sig"))
        d.update({k:v for k,v in saved.items() if k in ALLOWED and isinstance(v,str)})
    for k,v in pairs.items():
        if k not in ALLOWED:raise ValueError("Unsupported profile field")
        d[k]=str(v)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)
    return d
if __name__=="__main__":
    argv=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else sys.argv[1:]
    if len(argv)%2:raise SystemExit("Expected key/value pairs")
    update(dict(zip(argv[::2],argv[1::2])))

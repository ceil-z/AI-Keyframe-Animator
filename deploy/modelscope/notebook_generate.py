"""Generate one clip in an authorized GPU notebook and export to Blender."""
import argparse
import json
from pathlib import Path
from app import MODEL, run_inference
from prepare_models import license_accepted, weights_present

def generate_file(prompt, duration, seed, cfg, out):
    if not license_accepted():
        raise RuntimeError("Confirm model license and set AI_MOTION_ACCEPT_LICENSE=yes.")
    if not weights_present():
        raise RuntimeError("Prepare the models first using prepare_models.py.")
    if not prompt.strip() or len(prompt)>3000 or not .5<=duration<=12 or not 0<=seed<2147483647 or not 1<=cfg<=10:
        raise ValueError("Invalid motion parameters.")
    path=Path(out).expanduser()
    if not path.name.endswith(".hymotion.json"):
        raise ValueError("Output filename must end in .hymotion.json.")
    path.parent.mkdir(parents=True,exist_ok=True)
    motion=run_inference(prompt.strip(),float(duration),int(seed),float(cfg))
    motion.update(title=path.name[:-len(".hymotion.json")],prompt=prompt.strip(),
                  duration=float(duration),seed=int(seed),cfg_scale=float(cfg),
                  backend="HY_MOTION_MODELSCOPE_NOTEBOOK",model=MODEL)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(motion,ensure_ascii=False,allow_nan=False,separators=(",",":")),encoding="utf-8")
    tmp.replace(path)
    return path.resolve()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prompt",required=True,help="English action description")
    p.add_argument("--duration",type=float,default=2.)
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--cfg",type=float,default=5.)
    p.add_argument("--out",default="motion.hymotion.json")
    a=p.parse_args()
    print(generate_file(a.prompt,a.duration,a.seed,a.cfg,a.out))

if __name__=="__main__":
    main()

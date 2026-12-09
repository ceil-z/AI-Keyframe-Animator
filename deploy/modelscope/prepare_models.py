"""Prepare official HY-Motion weights on a user-controlled Studio.

Run only after accepting upstream licenses. Does not invoke a paid inference API.
ModelScope downloads motion + Qwen weights; exact OpenAI CLIP is fetched from HF Hub
(storage only, not ZeroGPU). The upstream code checkout is reused, not auto-updated.
"""
import json
import os
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parent
DATA=Path(os.environ.get("AI_MOTION_DATA_DIR",str(ROOT/".motion_runtime"))).expanduser().resolve()
REPO=DATA/"HY-Motion-1.0"
MODEL=os.environ.get("AI_MOTION_MODEL","HY-Motion-1.0-Lite").strip()
MODELS={"HY-Motion-1.0-Lite","HY-Motion-1.0"}
ORIGIN="https://github.com/Tencent-Hunyuan/HY-Motion-1.0.git"

def license_accepted():
    return os.environ.get("AI_MOTION_ACCEPT_LICENSE","").strip().lower() in {"yes","true","1"}

def checkpoint_dir():
    if MODEL not in MODELS:
        raise ValueError("Invalid AI_MOTION_MODEL")
    return REPO/"ckpts"/"tencent"/MODEL

def real_file(path,min_bytes=1):
    return path.is_file() and path.stat().st_size>=min_bytes

def encoder_ready(path):
    if not real_file(path/"config.json"):
        return False
    index=path/"model.safetensors.index.json"
    if index.is_file():
        try:
            files=set(json.loads(index.read_text(encoding="utf-8"))["weight_map"].values())
            return bool(files) and all(real_file(path/f,1024*1024) for f in files)
        except Exception:
            return False
    return real_file(path/"model.safetensors",1024*1024)

def weights_present():
    try:
        p=checkpoint_dir()
        return (real_file(REPO/"hymotion"/"utils"/"t2m_runtime.py")
            and real_file(p/"config.yml") and real_file(p/"latest.ckpt",1024*1024)
            and encoder_ready(REPO/"ckpts"/"Qwen3-8B")
            and encoder_ready(REPO/"ckpts"/"clip-vit-large-patch14"))
    except (OSError,ValueError):
        return False

def run(*args,cwd=None):
    subprocess.run(list(args),cwd=cwd,check=True)

def prepare():
    if not license_accepted():
        raise PermissionError("Review upstream licenses and set AI_MOTION_ACCEPT_LICENSE=yes.")
    p=checkpoint_dir()
    DATA.mkdir(parents=True,exist_ok=True)
    if not REPO.exists():
        run("git","clone","--depth","1",ORIGIN,str(REPO))
    if not (REPO/".git").is_dir():
        raise RuntimeError("Existing HY-Motion directory is not a Git checkout.")
    origin=subprocess.check_output(["git","remote","get-url","origin"],cwd=REPO,text=True).strip()
    if origin.rstrip("/") not in {ORIGIN,ORIGIN.removesuffix(".git")}:
        raise RuntimeError("Unexpected upstream repository; use the official Tencent repository.")
    run("git","lfs","pull",cwd=REPO)
    revision=subprocess.check_output(["git","rev-parse","HEAD"],cwd=REPO,text=True).strip()
    print("HY-Motion source revision:",revision,flush=True)
    from modelscope import snapshot_download as ms_download
    if not real_file(p/"latest.ckpt",1024*1024) or not real_file(p/"config.yml"):
        print("Downloading motion checkpoint from ModelScope...",flush=True)
        ms_download("Tencent-Hunyuan/HY-Motion-1.0",
                    local_dir=str(REPO/"ckpts"/"tencent"),
                    allow_patterns=[MODEL+"/*"])
    qwen=REPO/"ckpts"/"Qwen3-8B"
    if not encoder_ready(qwen):
        print("Downloading Qwen3-8B from ModelScope...",flush=True)
        ms_download("Qwen/Qwen3-8B",local_dir=str(qwen),
                    allow_patterns=["*.json","*.txt","*.jinja","*.safetensors","*.model"])
    clip=REPO/"ckpts"/"clip-vit-large-patch14"
    if not encoder_ready(clip):
        print("Downloading the exact OpenAI CLIP encoder from Hugging Face Hub (no inference quota)...",flush=True)
        from huggingface_hub import snapshot_download
        snapshot_download("openai/clip-vit-large-patch14",local_dir=str(clip),
                          allow_patterns=["*.json","*.txt","*.safetensors"])
    if not weights_present():
        raise RuntimeError("Required official files are missing or incomplete. Check model repository paths, license and download logs. Do not substitute the 336px CLIP model.")
    print("Weights ready. Real GPU inference still needs testing.",flush=True)
    return revision

if __name__=="__main__":
    prepare()

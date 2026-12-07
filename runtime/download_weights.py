import argparse
from pathlib import Path
from huggingface_hub import snapshot_download,hf_hub_download
p=argparse.ArgumentParser()
p.add_argument("--root",required=True)
p.add_argument("--model",choices=["HY-Motion-1.0","HY-Motion-1.0-Lite"],default="HY-Motion-1.0-Lite")
p.add_argument("--gguf",action="store_true")
a=p.parse_args();root=Path(a.root);root.mkdir(parents=True,exist_ok=True)
snapshot_download("tencent/HY-Motion-1.0",allow_patterns=[a.model+"/*"],local_dir=str(root/"tencent"))
# Prefer safetensors when present; avoid downloading duplicate TensorFlow/Flax artifacts.
snapshot_download("openai/clip-vit-large-patch14",allow_patterns=["*.json","*.txt","*.safetensors","pytorch_model.bin"],local_dir=str(root/"clip-vit-large-patch14"))
if a.gguf:
    # The actual Hugging Face filename is verified by the Hub; preserve tokenizer next to GGUF.
    from huggingface_hub import list_repo_files
    files=list_repo_files("Qwen/Qwen3-8B-GGUF")
    choices=[f for f in files if f.lower().endswith("q4_k_m.gguf")]
    if len(choices)!=1:raise RuntimeError("Could not select a unique Q4_K_M GGUF; choose a file manually: "+str(choices))
    dest=root/"GGUF";dest.mkdir(exist_ok=True)
    f=hf_hub_download("Qwen/Qwen3-8B-GGUF",filename=choices[0],local_dir=str(dest))
    # Ensure an exact basename available to the ComfyUI node scanner.
    import shutil
    target=dest/"Qwen3-8B-Q4_K_M.gguf"
    if Path(f).resolve()!=target.resolve():shutil.move(f,target)
    snapshot_download("Qwen/Qwen3-8B",allow_patterns=["*.json","*.txt","*.jinja"],local_dir=str(dest))
else:
    snapshot_download("Qwen/Qwen3-8B",allow_patterns=["*.json","*.txt","*.jinja","*.safetensors"],local_dir=str(root/"Qwen3-8B"))
print("Model download finished. A real inference test is still required.")

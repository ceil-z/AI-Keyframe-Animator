#!/bin/bash
set -euo pipefail
ROOT="$HOME/Library/Application Support/AIKeyframeAnimator"
readcfg() { /usr/bin/plutil -extract "$1" raw -o - "$ROOT/setup.json"; }
backend="$(readcfg backend)"
if [ "$backend" != HY_MOTION_LOCAL_BRIDGE ] && [ "$backend" != HY_MOTION_COMFYUI ];then echo "Cloud/external service: no local launch needed.";exit 0;fi
py="$(readcfg python)";device="$(readcfg device)"
[ -x "$py" ] || { echo "Missing managed Python. Run Setup.command again.";exit 1; }
unset DEEPSEEK_API_KEY AI_ANIMATOR_API_KEY HF_TOKEN HUGGINGFACE_HUB_TOKEN HY_MOTION_TOKEN
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
if [ "$backend" = HY_MOTION_LOCAL_BRIDGE ];then
  repo="$(readcfg hy_repo)";model="$(readcfg model)"
  cd "$repo"
  exec "$py" "$ROOT/runtime/hymotion_bridge.py" --repo "$repo" --device cpu --model "$model" --port 7861
else
  cd "$(readcfg comfy_root)"
  args=(main.py --listen 127.0.0.1 --port 8188)
  if [ "$device" = cpu ];then args+=(--cpu);else args+=(--lowvram);fi
  exec "$py" "${args[@]}"
fi

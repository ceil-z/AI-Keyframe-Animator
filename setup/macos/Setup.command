#!/bin/bash
# AI Keyframe Animator 4.2.2, macOS. Run in Terminal after extracting the entire archive.
set -euo pipefail
SOURCE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HOME/Library/Application Support/AIKeyframeAnimator"
ADDON="ai_keyframe_animator-4.2.2-blender42plus.zip"
LEGACY="ai_keyframe_animator-4.2.2-legacy36_41.zip"
mkdir -p "$ROOT/runtime"
if [ "$SOURCE" != "$ROOT" ]; then
  for f in Setup.command StartBackend.command "$ADDON" "$LEGACY" README.md README_zh.md USER_GUIDE_zh.md USER_GUIDE_en.md PUBLISH_zh.md PUBLISH_en.md FREE_CPU_zh.md FREE_CPU_en.md; do cp "$SOURCE/$f" "$ROOT/$f"; done
  cp -R "$SOURCE/runtime/." "$ROOT/runtime/"
fi
chmod u+x "$ROOT/Setup.command" "$ROOT/StartBackend.command"
readcfg() { /usr/bin/plutil -extract "$1" raw -o - "$ROOT/setup.json" 2>/dev/null || true; }
B="$(readcfg blender)"
if [ ! -x "$B" ]; then B="/Applications/Blender.app/Contents/MacOS/Blender"; fi
if [ ! -x "$B" ]; then B="$HOME/Applications/Blender.app/Contents/MacOS/Blender"; fi
if [ ! -x "$B" ]; then
  printf "Blender 3.6+ executable or .app path (e.g. /Applications/Blender.app): "
  IFS= read -r B
  case "$B" in *.app) B="$B/Contents/MacOS/Blender";; esac
fi
[ -x "$B" ] || { echo "Install Blender from https://www.blender.org/download/ first."; exit 1; }
profile() { "$B" --background --factory-startup --python-exit-code 1 --python "$ROOT/runtime/setup_profile.py" -- "$@"; }
ask() { printf "%s [y/N] " "$1"; IFS= read -r answer; [[ "$answer" == y || "$answer" == Y ]]; }
detect() {
  uname -m
  /usr/sbin/sysctl -n hw.memsize 2>/dev/null | awk '{printf "Unified/system RAM: %.1f GB\n",$1/1073741824}'
  df -h "$ROOT"
  "$B" --version | sed -n '1p'
  echo "Profile: $(readcfg profile). Apple Silicon/Intel Mac: start with free procedural CPU; MDM/DiP manual setup; local HY-Motion/ComfyUI experimental."
}
install_addon() {
  if pgrep -x Blender >/dev/null || pgrep -x blender >/dev/null; then echo "Save and quit all Blender windows first."; return 1; fi
  ver="$("$B" --version | sed -n '1p')"
  if [[ ! "$ver" =~ Blender\ ([0-9]+)\.([0-9]+)\.([0-9]+) ]]; then echo "Unknown Blender version: $ver";return 1;fi
  major="${BASH_REMATCH[1]}"; minor="${BASH_REMATCH[2]}"
  if [ "$major" -lt 3 ] || { [ "$major" -eq 3 ] && [ "$minor" -lt 6 ]; };then echo "Blender >=3.6 required";return 1;fi
  echo "$ver : $B"
  ask "Install/update to this Blender?" || return 0
  profile blender "$B" || return 1
  if [ "$major" -eq 3 ] || { [ "$major" -eq 4 ] && [ "$minor" -lt 2 ]; };then
    echo "Legacy compatibility is experimental."
    "$B" --background --python-exit-code 1 --python "$ROOT/runtime/install_legacy.py" -- "$ROOT/$LEGACY" || return 1
  else
    "$B" --command extension install-file -r user_default --enable "$ROOT/$ADDON" || return 1
  fi
  "$B" --background --python-exit-code 1 --python "$ROOT/runtime/configure_blender.py" -- apply || return 1
  echo "Installation command succeeded. Start Blender and test the actual functions."
}
cloud() {
  profile profile Cloud backend HY_MOTION_HF_OFFICIAL base_url https://tencent-hy-motion-1-0.hf.space model HY-Motion-1.0-Lite
}
python310() {
  printf "Python 3.10 executable (return = python3.10 in PATH): " >&2
  IFS= read -r py
  if [ -z "$py" ];then py="$(command -v python3.10 || true)";fi
  [ -n "$py" ] && [ -x "$py" ] || { echo "Install Python 3.10 from python.org or your package manager." >&2;return 1; }
  "$py" -c 'import sys;assert sys.version_info[:2]==(3,10),sys.version' || return 1
  printf '%s\n' "$py"
}
clone_repo() {
  url="$1";dest="$2"
  if [ -d "$dest/.git" ];then echo "Reusing $dest (no automatic update)"; return 0;fi
  [ ! -e "$dest" ] || { echo "Existing non-Git directory: $dest";return 1; }
  git clone --depth 1 "$url" "$dest"
}
official_cpu() {
  # Explicitly CPU: upstream runtime does not select MPS automatically.
  echo "Experimental CPU mode. Full Qwen encoder is large; allow >=60 GB disk, ample RAM."
  [ "$(uname -m)" = arm64 ] || { echo "Intel Mac: use cloud or an externally tested backend; this CPU installer targets arm64.";return 1; }
  ask "Download and execute official HY-Motion code and weights?" || return 0
  command -v git >/dev/null && git lfs version >/dev/null || { echo "Install Git and Git LFS first.";return 1; }
  py="$(python310)" || return 1
  data="$(readcfg data_root)";data="${data:-$ROOT}"
  mkdir -p "$data"
  h="$data/HY-Motion-1.0";v="$data/venv-hy-cpu"
  clone_repo https://github.com/Tencent-Hunyuan/HY-Motion-1.0.git "$h" || return 1
  git -C "$h" lfs pull || return 1
  [ -x "$v/bin/python" ] || "$py" -m venv "$v" || return 1
  vp="$v/bin/python"
  "$vp" -m pip install --upgrade pip || return 1
  "$vp" -m pip install torch==2.5.1 torchvision==0.20.1 || return 1
  "$vp" "$ROOT/runtime/filter_requirements.py" "$h/requirements.txt" "$ROOT/hy_requirements_managed.txt" official || return 1
  "$vp" -m pip install -r "$ROOT/hy_requirements_managed.txt" || return 1
  "$vp" -m pip check || return 1
  "$vp" "$ROOT/runtime/download_weights.py" --root "$h/ckpts" --model HY-Motion-1.0-Lite || return 1
  (cd "$h" && "$vp" -c 'from hymotion.utils.t2m_runtime import T2MRuntime;from hymotion.pipeline.body_model import construct_smpl_data_dict') || return 1
  profile profile Official-CPU-mac backend HY_MOTION_LOCAL_BRIDGE base_url http://127.0.0.1:7861 model HY-Motion-1.0-Lite python "$vp" device cpu hy_repo "$h" || return 1
  echo "Dependencies/weights prepared. Start backend and run a real short generation before relying on it."
}
comfy_existing() {
  echo "Experimental ComfyUI integration for an EXISTING source checkout + isolated Python."
  echo "Install ComfyUI separately from https://github.com/Comfy-Org/ComfyUI (Apple Silicon MPS or CPU)."
  printf "ComfyUI root containing main.py: "; IFS= read -r c
  printf "Python executable for THAT ComfyUI environment: "; IFS= read -r py
  [ -f "$c/main.py" ] && [ -x "$py" ] || { echo "Invalid ComfyUI/Python path";return 1; }
  ask "Install HY-Motion custom node, dependencies and weights into this ComfyUI? (Back up your environment first.)" || return 0
  c="$(cd "$c" && pwd)"
  node="$c/custom_nodes/ComfyUI-HY-Motion1"
  clone_repo https://github.com/jtydhr88/ComfyUI-HY-Motion1.git "$node" || return 1
  "$py" "$ROOT/runtime/filter_requirements.py" "$node/requirements.txt" "$ROOT/comfy_requirements_managed.txt" comfy || return 1
  "$py" -m pip install -r "$ROOT/comfy_requirements_managed.txt" "transformers>=4.53.3" gguf sentencepiece || return 1
  "$py" -m pip check || return 1
  "$py" "$ROOT/runtime/download_weights.py" --root "$c/models/HY-Motion/ckpts" --model HY-Motion-1.0-Lite --gguf || return 1
  mkdir -p "$c/custom_nodes/ai_animator_comfy_output"
  cp "$ROOT/runtime/ai_animator_comfy_output/"*.py "$c/custom_nodes/ai_animator_comfy_output/"
  device=auto
  if ask "Force CPU rather than ComfyUI's detected accelerator?";then device=cpu;fi
  profile profile ComfyUI-mac backend HY_MOTION_COMFYUI base_url http://127.0.0.1:8188 model HY-Motion-1.0-Lite gguf Qwen3-8B-Q4_K_M.gguf python "$py" comfy_root "$c" device "$device" || return 1
  echo "Prepared; verify real inference. MPS/CPU compatibility is not guaranteed."
}
# Persist a profile only if missing; don't reset an existing local backend.
if [ ! -f "$ROOT/setup.json" ];then profile blender "$B";fi
while true;do
  printf '\nAI Keyframe Animator 4.2.2 — macOS setup\n'
  printf '%s\n' "1 Hardware/status" "2 Cloud HY-Motion" "3 FlowHMR upstream / browser video demo" "4 Experimental official CPU (Apple Silicon)" "5 Experimental integration into existing ComfyUI" "6 Install/update Blender add-on" "7 Start local backend" "8 Change model storage directory" "9 Select another Blender" "10 Free procedural CPU (no extra dependencies)" "0 Exit"
  printf "Choice (Enter = quick setup using current profile): "
  IFS= read -r opt || exit 0
  case "$opt" in
    "") detect; install_addon || echo "Setup incomplete. Review logs or install the inner ZIP manually.";;
    1) detect;;
    2) cloud || echo "Profile update failed";;
    3) /usr/bin/open "https://github.com/flowhmr/flowhmr"; echo "Use the upstream hosted demo (upload only videos you consent to send), export FBX, import into motion queue. No native Windows desktop MCP on Mac.";;
    4) official_cpu || echo "CPU setup incomplete; free procedural CPU remains available.";;
    5) comfy_existing || echo "ComfyUI setup incomplete; free procedural CPU remains available.";;
    6) install_addon || echo "Installation incomplete";;
    7) /usr/bin/open -a Terminal "$ROOT/StartBackend.command";;
    8) printf "Absolute folder: ";IFS= read -r d; if [[ "$d" == /* ]];then mkdir -p "$d" && profile data_root "$d";else echo "Absolute path required";fi;;
    9) printf "Blender.app or executable path: ";IFS= read -r d;case "$d" in *.app) d="$d/Contents/MacOS/Blender";;esac;if [ -x "$d" ];then B="$d";profile blender "$B";else echo "Not executable";fi;;
    10) profile profile Free-CPU backend FREE_PROCEDURAL base_url ""; echo "See FREE_CPU_zh.md for MDM/DiP.";;
    0) exit 0;;
    *) echo "Unknown choice";;
  esac
done

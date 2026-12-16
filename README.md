# AI Keyframe Animator 4.4.0 · Unified Motion Studio

> **4.4.0: simplification and stability preview.** The Universal Prop Studio (rigid-prop interaction) has been removed entirely to keep the add-on focused on character motion. New users still default to procedural CPU with the text-motion no-cloud-cost lock; all eight text-motion backends remain available. This release fixes unkeyed-bone offset accumulation and Euler discontinuities in local refinement, missing hips channels and AXIS_ANGLE baking in stitching/multi-actor retargeting, corrupt `.hymotion.json` handling, the extra SMART seam frame, and common English phrasing in procedural text motion. Real neural inference remains unverified. [CPU guide](docs/FREE_CPU_en.md).


**Video mocap, text-to-motion, motion stitching and skeletal animation tools for Blender**

**English** | [简体中文](README_zh.md)

[Complete English guide](docs/USER_GUIDE_en.md) · [完整中文手册](docs/USER_GUIDE_zh.md) · [Publishing guide](docs/PUBLISH_en.md) · [中文发布指南](docs/PUBLISH_zh.md)

An independent Blender add-on integrating FlowHMR video motion, HY-Motion text-to-motion, DeepSeek direction, motion libraries, retargeting and local skeletal refinement.

> Cross-platform preview. The online bootstrap packages do not include Blender, third-party executables, large model weights, user credentials or licensed SMPL-H/MANO files. Windows/macOS setup and real GPU inference have not been validated end to end. The Blender UI remains primarily Chinese; the complete English guide maps actual Chinese labels to English explanations.


## What's new in 4.4.0

- Removed the Universal Prop Studio (rigid-prop interaction) module, panel, operators and scene settings completely, simplifying the add-on to video mocap, text-to-motion, motion stitching and skeletal refinement.
- AI/local refinement: fixed unkeyed-bone offset accumulation across frames and Euler wraparound; smoothing, arm-clearance and grounding repair share the continuous conversion.
- Stitching and multi-actor retargeting: missing hips channels no longer raise errors; AXIS_ANGLE bones are baked with their rotation mode; invalid `.hymotion.json` files are skipped with a warning; SMART seams no longer add one extra frame.
- Procedural text motion accepts common English phrasings such as `raises both arms`.
- Existing prop Actions or prop-related custom data in older projects are preserved as ordinary data but no longer have a panel entry.

## 4.2.0: smart stitching and ModelScope

- Smart stitching (default), dynamics-aware bridge and phase-matched crossfade; seam contact correction, phase matching and root-motion continuity. Results depend on the rig and motion.
- Collapsible, searchable library and long queue with adjustable row count; no fixed clip-count cap, subject to memory and timeline limits. Remove entries or recoverably move source files; protection checks open scenes only.
- Save/restore and import/export editable `.aistitch.json` recipes. One archive per successful bake; pending archive retained on failure; previous Actions retained. Recipes reference source files. Trimming must retain at least two source frames; regenerate to see changes.
- CPU-only computers can use HF cloud or a separately deployed ModelScope Studio. Configure the actual HTTPS Gradio root, dedicated access key and matching model, then test. Download `AI_Motion_Studio-4.4.0-ModelScope-Deploy.zip` for deployment or GPU Notebook export. A ModelScope account token alone is not a motion inference API.
- Optional fallback on explicit HF quota exhaustion to an authorized ModelScope/local bridge/ComfyUI service; disabled by default, no fallback on uncertain network failure. Direct English prompts can skip the LLM director; valid matching cached motion is reused. ModelScope has its own quotas and possible costs; unlimited free inference is not promised.
- The existing Windows/macOS wizard handles HF and local setup. Configure ModelScope manually in Blender's Backend Center. Recheck the selected backend and any legacy custom URL/key after applying a profile. HF keys are not reused for other backends.


## 02 Download and package selection

| Release asset | Purpose |
|---|---|
| `AI_Keyframe_Animator-4.4.0-Windows-Setup.zip` | Windows configuration wizard with both Blender archives |
| `AI_Keyframe_Animator-4.4.0-macOS-Setup.zip` | macOS configuration wizard with both Blender archives |
| `ai_keyframe_animator-4.4.0-blender42plus.zip` | Blender 4.2+ extension |
| `ai_keyframe_animator-4.4.0-legacy36_41.zip` | Blender 3.6–4.1 legacy add-on, experimental |
| `AI_Motion_Studio-4.4.0-ModelScope-Deploy.zip` | ModelScope Studio / Notebook deployment files |
| `USER_GUIDE_zh.md` / `USER_GUIDE_en.md` | Standalone complete Chinese and English manuals |
| `SHA256SUMS.txt` | Integrity checksums for release assets |

Extract the entire Setup ZIP; do not install the outer archive as a Blender extension. Both Setup packages include English and Chinese README files, complete guides and license notices. If you already have the required backends, install only the appropriate inner add-on archive.

Compatibility targets: Blender 3.6, 4.0 and 4.1 use experimental legacy packaging; 4.2–4.5 are the main target range (4.5 LTS recommended); 5.x has Action API compatibility code but still needs version-specific testing. Versions below 3.6 are unsupported. Linux supports manual installation, not a managed installer. Third-party inference is not guaranteed on Windows ARM or Intel Mac. The planned CI matrix covers selected Blender versions and Action smoke tests, not every function.

Before installation: obtain the appropriate [Blender build](https://www.blender.org/download/) for your OS and CPU architecture; ensure sufficient disk space and internet access; obtain your own service credentials where required. Back up projects, preferences and existing add-ons. To compare a release checksum, use `Get-FileHash -Algorithm SHA256 "filename.zip"` in Windows PowerShell or `shasum -a 256 "filename.zip"` in macOS Terminal. Obtain the expected checksum from a trusted release source.

## 03 Windows installation and configuration

### Quick installation

1. Save your projects and quit all Blender windows. Extract the Windows Setup ZIP and double-click `Setup.cmd`.
2. Press Enter (option 11) for quick setup: inspect hardware, keep an existing backend profile (cloud for a new installation), optionally install or reuse FlowHMR, detect the Blender version and choose its archive.
3. Confirm the target Blender installation. If it is not found, enter the full path to `blender.exe`. Use option 12 to select a different installation.
4. If FlowHMR is already installed, give its executable path rather than downloading it again. Otherwise, the wizard attempts to fetch and extract the designated upstream release. If this fails, download it manually and supply its path.
5. Start Blender, press N in the 3D Viewport and select `AI 动画` (AI Animation). Open the backend center, enter your own API credentials and test the services.

| Menu | Meaning |
|---|---|
| 1 | Hardware, disk and current profile |
| 2 | Save cloud HY-Motion profile |
| 3 | Download / bind FlowHMR Windows |
| 4 | Official local CUDA, Lite / Standard |
| 5 | Experimental official CPU |
| 6 | Experimental low-memory ComfyUI |
| 7 | Install / update Blender add-on and apply profile |
| 8 | Start installed local text-to-motion backend |
| 9 | Open installation directory |
| 10 | Change storage for future program/model downloads; does not move existing files |
| 11 / Enter | Quick setup |
| 12 | Select another Blender |
| 0 | Exit |

Managed scripts are stored under `%LOCALAPPDATA%\AIKeyframeAnimator`; the profile is `setup.json`. PowerShell uses a process-scoped execution-policy argument, not a global policy change. If organizational security rules prevent execution, follow approved installation procedures or install the inner ZIP manually.

### FlowHMR Windows video backend

Projects: [FlowHMR-Windows](https://github.com/xiaoerofficial021-collab/FlowHMR-Windows) and [upstream FlowHMR](https://github.com/flowhmr/flowhmr).

The wizard handles the desktop program download or path binding. In the desktop app, select a supported runtime for your hardware, obtain public model weights, sign in to the [official SMPL-H/MANO site](https://mano.is.tue.mpg.de/) for the licensed assets, and import them as requested by the desktop app. Enable MCP, normally at `http://127.0.0.1:60551/mcp`. If the app requires an access token, enter that token in Blender. Generate a short clip in the desktop app before testing Blender's MCP connection.

CPU/XPU finger refinement and accelerator support depend on the installed FlowHMR release; HaMeR is not guaranteed for every backend. Do not expose MCP to the public internet.

### Local text-to-motion on Windows

Options 4, 5 and 6 download the selected dependencies and models only after confirmation. The default procedural CPU profile does not require all model downloads. Check hardware and disk with option 1; choose another storage location with option 10 if needed. Budget roughly 60 GB or more for the official environment and about 50 GB or more for ComfyUI, plus FlowHMR storage. Actual requirements vary.

- Option 4: NVIDIA CUDA. Install/reuse Python 3.10, Git, Git LFS, an isolated virtual environment, suitable PyTorch wheels and official weights. Lite is the default; Standard can be selected explicitly. Newer PyTorch combinations for RTX 50-series cards remain experimental.
- Option 5: official CPU experiment. Full encoders can require substantial RAM; successful inference or usable performance on a 32 GB system is not guaranteed.
- Option 6: reuse a standard ComfyUI Windows portable installation or fetch the appropriate portable release, then install HY-Motion nodes, the GGUF encoder and this project's output node. Intel XPU, AMD, NVIDIA and CPU support depend on the actual runtime. Back up other ComfyUI projects before modifying their environment.

After setup succeeds, use option 7 to apply the profile and option 8 or `StartBackend.cmd` to launch the backend. Blender can also launch it from Backend Center. Connection tests inspect service interfaces, nodes or weights; generate a real short clip to validate inference. If local setup fails, keep local procedural CPU or explicitly select option 2 then 7 and manually unlock in Blender after checking costs. No automatic cloud fallback uploads your prompts.

## 04 macOS installation and configuration

### Quick installation

Install Blender for your Intel or Apple Silicon machine, save projects and quit Blender. Extract the macOS Setup ZIP and double-click `Setup.command`. If it is not recognized as executable, open Terminal in the extracted directory and run `bash ./Setup.command`; there is no need to disable Gatekeeper. The wizard checks `/Applications/Blender.app` and your user Applications directory, or accepts the full path to another `.app` or executable. Press Enter for quick installation using the current profile; new users default to procedural CPU.

| Menu | Meaning |
|---|---|
| 1 | Hardware/status |
| 2 | Cloud HY-Motion |
| 3 | FlowHMR upstream / browser video demo |
| 4 | Experimental official CPU (Apple Silicon) |
| 5 | Experimental integration into existing ComfyUI |
| 6 | Install/update Blender add-on |
| 7 | Start local backend |
| 8 | Change model storage directory |
| 9 | Select another Blender |
| Enter | Quick setup using current profile |
| 0 | Exit |

The managed directory is `~/Library/Application Support/AIKeyframeAnimator`. This is an English Terminal wizard, not a signed or notarized `.app` or `.pkg`. Both language guides describe its operations.

### Video mocap on Mac

FlowHMR-Windows is not a native macOS executable. Use the browser demo linked from the [upstream FlowHMR project](https://github.com/flowhmr/flowhmr) if appropriate and if you consent to uploading the video; download an available FBX and import it into the motion library. Alternatively, import FBX created on another machine. Direct MCP is only an option if the service implements the compatible protocol and both sides can access the required input/output paths. Generic cross-machine file transfer and a native Mac FlowHMR desktop integration are not implemented.

### Experimental local HY-Motion on Apple Silicon

Before selecting option 4, install Python 3.10, Git and Git LFS. The wizard creates a virtual environment and downloads official Lite weights plus the full local encoders. This path explicitly uses CPU, not automatic MPS acceleration; the managed CPU route is not offered for Intel Mac.

Option 5 requires an existing isolated ComfyUI source installation and its Python environment. Specify its directory, confirm installation of nodes and weights, and choose forced CPU or ComfyUI's detected accelerator. Real MPS operator compatibility must be tested. After setup, use 6 to apply and 7 to launch, or run `StartBackend.command`. To return to cloud, use 2 and 6, then explicitly unlock in Blender after checking costs. Avoid large model downloads before evaluating whether your hardware is suitable.

## 05 Manual installation and upgrades

- Blender 4.2+: Edit → Preferences → Get Extensions → menu → Install from Disk. Select `ai_keyframe_animator-4.4.0-blender42plus.zip`.
- Blender 3.6–4.1: Edit → Preferences → Add-ons → Install, select `ai_keyframe_animator-4.4.0-legacy36_41.zip` and enable the add-on.
- Linux: use the relevant archive above, start a compatible backend manually and configure its address.
- Before upgrading, quit Blender and back up projects and preferences. Do not enable legacy and extension copies simultaneously; the project retains its original ID. Applying the setup profile changes backend settings but not the existing LLM key. Manual ZIP installation does not provision external programs or models.
- After switching Blender versions, select the actual executable in setup and retest. Uninstalling the add-on does not remove model files, runtimes or caches. Back up and identify the directories before cleaning them; do not delete unrelated ComfyUI or FlowHMR projects.

## 06 AI backends and hardware selection

| Hardware | Suggested text-to-motion backend |
|---|---|
| CPU / integrated graphics / limited RAM | Procedural CPU first; MDM/DiP CPU experimental; cloud optional |
| Windows NVIDIA 6–16 GB | Cloud or experimental ComfyUI Lite |
| Windows NVIDIA 24 GB | Evaluate official Lite |
| Windows NVIDIA 26 GB+ | Evaluate official Standard or Lite |
| Intel Arc / AMD | Cloud first; experimental Windows ComfyUI XPU/ROCm |
| Apple Silicon | Procedural CPU; experimental MDM/DiP / existing ComfyUI MPS |
| Intel Mac | Cloud or externally validated service |

The full official model's reference VRAM requirements exclude optional prompt engineering. Shared system memory is not dedicated VRAM. Peak memory, runtime and operator compatibility are not validated here. DeepSeek may remain a cloud service; it does not replace HY-Motion's internal local encoders. An HF token does not grant unlimited free compute. Local HY-Motion avoids HF cloud GPU quotas, but remote DeepSeek and other services still have fees and limits.

| Service | Default address | Purpose |
|---|---|---|
| DeepSeek | `https://api.deepseek.com/v1` | Translation, direction and AI refinement |
| HF HY-Motion | `https://tencent-hy-motion-1-0.hf.space` | Cloud character motion |
| Local bridge | `http://127.0.0.1:7861` | Official CPU/CUDA character motion |
| ComfyUI | `http://127.0.0.1:8188` | Configured community backend |
| FlowHMR MCP | `http://127.0.0.1:60551/mcp` | Desktop video mocap |

## 07 First run and acceptance tests

Launch Blender → press N in the 3D Viewport → `AI 动画`. Apply the configuration and test the LLM, HY-Motion and FlowHMR services as applicable to your installation. Enter your own keys and keep them out of public screenshots.

Import a skinned character, select its Armature and first generate a 2–3-second English action, for example `A person walks forward for two steps.` For video, try a short, static-camera single-person clip. Check frame range, motion, root translation and orientation. Test stitching with two clips and local skeletal refinement. Save a separate test project before tackling complicated shots.

A successful connection alone is not acceptance: text-to-motion must actually produce, import and play a clip; video mocap must export/import real motion; stitching must have acceptable seams; refinement must keep feet grounded and reduce jitter without disturbing other bones. Read backend logs when a test fails.


## Features and complete documentation

| Module | Capability |
|---|---|
| Backend Center | Configure local/cloud services and test connectivity |
| FlowHMR | Single/multi-person video motion capture through compatible desktop MCP; cross-platform FBX import |
| HY-Motion | Single text-motion clips and LLM-assisted story segmentation |
| Motion library | FBX/BVH/HY-Motion JSON, retargeting, ordering, transition bridges and crossfades |
| Skeletal refinement | Ground correction, quaternion smoothing, arm clearance and AI edits |

The full manual contains installation and backend configuration, all major panel settings/defaults, troubleshooting, privacy, licensing and validation boundaries. See [English guide](docs/USER_GUIDE_en.md) or [Chinese guide](docs/USER_GUIDE_zh.md). The Setup archives include both guides at their root.

## Development and release

Source: `addon/ai_keyframe_animator/`; runtime: `runtime/`; setup: `setup/`; CI: `.github/workflows/release.yml`.

Use Python 3.11+:

```bash
python -m pip install numpy
python -m unittest discover -s tests -p "test_*.py"
python scripts/build_release.py
```

Push the matching version tag `v4.4.0` to trigger the release workflow. All configured tests must pass before it creates the preview Release containing five ZIP archives, both standalone manuals and checksums. See the [publishing guide](docs/PUBLISH_en.md) for first publication and updates. The workflow has been prepared, not remotely executed. The Blender CI matrix covers selected registration and Action smoke tests, not real model inference or complete installation validation.

See [LICENSE](LICENSE), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), [SECURITY.md](SECURITY.md) and [VALIDATION.md](VALIDATION.md). Confirm source redistribution rights before publishing. Third-party model and software licenses apply separately. No external models or personal API keys are redistributed.

## Credits

- [FlowHMR](https://github.com/flowhmr/flowhmr) and [FlowHMR-Windows](https://github.com/xiaoerofficial021-collab/FlowHMR-Windows)
- [HY-Motion 1.0](https://github.com/Tencent-Hunyuan/HY-Motion-1.0)
- [ComfyUI](https://github.com/Comfy-Org/ComfyUI) and [ComfyUI-HY-Motion1](https://github.com/jtydhr88/ComfyUI-HY-Motion1)
- DeepSeek and other user-configured LLM services

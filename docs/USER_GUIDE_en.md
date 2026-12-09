# AI Keyframe Animator 4.2.2 — Complete Installation and User Guide

> **4.2.2: unified multi-backend preview.** New users default to procedural CPU and the text-motion no-cloud-cost lock. All eight backends remain available. The lock permits procedural CPU, MDM, DiP and loopback-only local HY-Motion/ComfyUI; it skips the director API, uses direct English prompts (procedural supports Chinese) and blocks remote fallbacks. Cloud/custom service use requires explicit manual unlocking; applying setup profiles never unlocks access. Independent services may themselves contact external providers. All neural models require separate dependencies and weights; real inference remains unverified. [CPU guide](FREE_CPU_en.md).


**Cross-platform preview · Unified Motion Studio**

This guide covers the 4.2.0 Windows and macOS online setup packages and both Blender add-on archives. The English and Chinese guides describe the same features. The add-on UI itself is still primarily Chinese; English descriptions below retain important Chinese control names so that English-speaking users can locate them. This is documentation localization, not a fully localized UI.

> This is a preview, not a complete offline installer. Windows/macOS installation, all Blender versions, and real model inference have not been validated end to end. Use a test project first. Blender, third-party executables, model weights, licensed body models, and personal API credentials are not bundled.


## Previous release: 4.2.0: smart stitching and ModelScope

- Smart stitching (default), dynamics-aware bridge and phase-matched crossfade; seam contact correction, phase matching and root-motion continuity. Results depend on the rig and motion.
- Collapsible, searchable library and long queue with adjustable row count; no fixed clip-count cap, subject to memory and timeline limits. Remove entries or recoverably move source files; protection checks open scenes only.
- Save/restore and import/export editable `.aistitch.json` recipes. One archive per successful bake; pending archive retained on failure; previous Actions retained. Recipes reference source files. Trimming must retain at least two source frames; regenerate to see changes.
- CPU-only computers can use HF cloud or a separately deployed ModelScope Studio. Configure the actual HTTPS Gradio root, dedicated access key and matching model, then test. Download `AI_Motion_Studio-4.2.2-ModelScope-Deploy.zip` for deployment or GPU Notebook export. A ModelScope account token alone is not a motion inference API.
- Optional fallback on explicit HF quota exhaustion to an authorized ModelScope/local bridge/ComfyUI service; disabled by default, no fallback on uncertain network failure. Direct English prompts can skip the LLM director; valid matching cached motion is reused. ModelScope has its own quotas and possible costs; unlimited free inference is not promised.
- The existing Windows/macOS wizard handles HF and local setup. Configure ModelScope manually in Blender's Backend Center. Recheck the selected backend and any legacy custom URL/key after applying a profile. HF keys are not reused for other backends.


## Contents

1. Feature overview
2. Download and package selection
3. Windows installation and configuration
4. macOS installation and configuration
5. Manual installation and upgrades
6. AI backends and hardware selection
7. First run and acceptance tests
8. Backend center and API preferences
9. Video motion capture and multi-character scenes
10. Text-to-motion (HY-Motion)
11. Motion library, retargeting and stitching
12. Local skeletal refinement and simple motion
13. Universal Prop Studio: controls and examples
14. Troubleshooting, privacy and limitations

## 01 Feature overview

| Panel (actual Chinese label) | Purpose |
|---|---|
| 0. 安装向导 / 后端中心 — Setup / Backend Center | Apply configuration; launch and test services |
| 1. 本机 FlowHMR 视频动捕 & 多人互动 — Video Mocap & Multi-actor | Video-to-skeleton motion, person selection, job history, synchronized actors |
| 2. 文字直出长动捕 (HY-Motion 1.0) — Text-to-Motion | Single clips, automatic story segmentation, cached clips |
| 3. 电影长动作无缝拼接 (动作库/队列) — Motion Library / Stitching | Browse FBX, BVH and HY-Motion JSON, arrange clips, retarget and blend |
| 4. AI 骨骼局部精修 & 简单动作 — Skeletal Refinement | Local grounding, smoothing, arm clearance, AI refinement |
| 通用道具交互 · Universal Prop Studio | Rigid-prop sockets, pickup/place, gripping, playing instruments, hover, throwing and dribbling |

Workflow: import a skinned character and select its Armature; generate or import character motion, stitch and refine it; then plan and bake a separate Action for a rigid prop. Replan and rebake the prop after changing character motion. Automatic retargeting does not guarantee support for every bone naming convention or specialized control rig.

## 02 Download and package selection

| Release asset | Purpose |
|---|---|
| `AI_Keyframe_Animator-4.2.2-Windows-Setup.zip` | Windows configuration wizard with both Blender archives |
| `AI_Keyframe_Animator-4.2.2-macOS-Setup.zip` | macOS configuration wizard with both Blender archives |
| `ai_keyframe_animator-4.2.2-blender42plus.zip` | Blender 4.2+ extension |
| `ai_keyframe_animator-4.2.2-legacy36_41.zip` | Blender 3.6–4.1 legacy add-on, experimental |
| `AI_Motion_Studio-4.2.2-ModelScope-Deploy.zip` | ModelScope Studio / Notebook deployment files |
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

- Blender 4.2+: Edit → Preferences → Get Extensions → menu → Install from Disk. Select `ai_keyframe_animator-4.2.2-blender42plus.zip`.
- Blender 3.6–4.1: Edit → Preferences → Add-ons → Install, select `ai_keyframe_animator-4.2.2-legacy36_41.zip` and enable the add-on.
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

Import a skinned character, select its Armature and first generate a 2–3-second English action, for example `A person walks forward for two steps.` For video, try a short, static-camera single-person clip. Check frame range, motion, root translation and orientation. Test stitching with two clips, then plan and bake one prop. Save a separate test project before tackling complicated shots.

A successful connection alone is not acceptance: text-to-motion must actually produce, import and play a clip; video mocap must export/import real motion; stitching must have acceptable seams; prop baking must create an Action with suitable contacts, dimensions and ground clearance. Read backend logs when a test fails.

## 08 Backend center and API preferences

### Backend Center (安装向导 / 后端中心)

Open the 3D Viewport sidebar (N) → `AI 动画` → panel 0.

| Chinese control / English meaning | Details |
|---|---|
| 打开安装/维护向导 — Open setup/maintenance | Launch the managed Windows/macOS script; may be absent after manual ZIP installation |
| 应用安装向导配置 — Apply setup profile | Read `setup.json`; set text-motion backend, URL, model and Windows FlowHMR path; retain LLM settings and key |
| 文生动作引擎 — Text-to-motion backend | Official HF cloud, ModelScope Studio, official local bridge, local ComfyUI, custom Gradio |
| 服务地址 — Service address | Cloud Space; bridge port 7861; ComfyUI port 8188 |
| 本地动作模型 — Local model | Lite by default; match installed weights and running service |
| ComfyUI GGUF 文件名 — Encoder filename | Default `Qwen3-8B-Q4_K_M.gguf`; must match actual node options |
| 本地推理等待上限 — Local timeout | 3600 seconds by default; longer timeout does not resolve OOM |
| 启动已安装的本地动作后端 — Start local backend | Launch configured console; actual generation still needs testing |
| 测试 HY-Motion 服务连接 — Test HY-Motion | Test interface/nodes/weight presence, not successful inference |
| FlowHMR 程序/地址/令牌 — Program/URL/token | Windows executable, MCP address and optional token |
| 启动 FlowHMR、测试 MCP — Launch/test MCP | Start Windows app; enable MCP in it on first use |

### DeepSeek / LLM configuration

Edit → Preferences → installed AI Keyframe Animator add-on or extension, or open preferences from Backend Center.

| Setting | Default / purpose |
|---|---|
| 模型服务商 — Provider | Official DeepSeek; other existing OpenAI-compatible services, Ollama or custom |
| Base URL | `https://api.deepseek.com/v1` |
| API Key | Empty; enter your own key or use the appropriate environment variable, e.g. `DEEPSEEK_API_KEY` or `AI_ANIMATOR_API_KEY` |
| 模型名称 — Model ID | Source default `deepseek-flash`; if unsupported by your account, use a valid service model ID and test |
| 思考强度 — Reasoning effort | Auto; off, low, medium, high available; complex requests may need more output budget |
| 随机度 — Temperature | 0.4 |
| 最大输出 Token — Max output tokens | 16384; adjust for complexity and endpoint limits |
| 超时 — Timeout | 180 seconds |
| 单骨架最大识别骨骼数 — Bone limit | 80; limits context in Object Mode |
| JSON 严格模式 — Strict JSON | On; original client attempts fallback if the endpoint lacks support |

Remote requests require Blender's online access permission where applicable. HF tokens do not remove cloud GPU quotas. DeepSeek requests have service and billing limits. The local bridge/ComfyUI do not transmit HF or DeepSeek keys; Chinese translation or story segmentation may still invoke the configured LLM. Never include credentials in shared projects or release packages.

### HY-Motion common configuration

| Setting | Description |
|---|---|
| 引导强度 CFG — Guidance | Default 5.0, UI range 1–10; text adherence |
| 生成动作保存目录 — Output directory | Falls back to `Documents/AI_Motion_Library` when no directory or alternative library is set |
| 网络代理 — Proxy | Blank for cloud auto; DIRECT for direct connection; or specify proxy. New local backends bypass system proxy |
| 访问 Token — Access token | HF token or relevant self-hosted credential for cloud/custom mode; not needed by the new local backends |
| 自定义 Gradio — Custom service | Must implement the original `/generate_motion_func` convention and embedded SMPL-H JSON response; not every Gradio service is compatible |

### FlowHMR MCP configuration

| Setting | Description |
|---|---|
| MCP 地址 — MCP URL | `http://127.0.0.1:60551/mcp` |
| MCP Token | Match token set in desktop app if enabled |
| 导出骨骼预设 — Export skeleton | Mixamo by default; native FlowHMR SMPL-H also available |
| 导出库 — Export directory | Motion file location; blank can fall back to add-on library |
| 程序 — Program | Actual `FlowHMR.exe` path on Windows |

## 09 Video motion capture and multi-character scenes

### Single-person video: from video to character

This direct submission workflow requires the compatible FlowHMR desktop MCP; on macOS use the FBX import alternative in section 04.

1. Prepare FlowHMR runtime and models in the desktop app and start MCP.
2. Import a skinned GLB/FBX character into Blender and select its Armature. A prop is not required for video mocap.
3. Expand `1. 本机 FlowHMR 视频动捕 & 多人互动` and test MCP.
4. Choose a local MP4/MOV/AVI/MKV/WEBM or other supported video; use automatic protagonist selection for a single actor.
5. Review parameters and click `提交视频到 FlowHMR 动捕并接续` (Submit video for mocap and stitching).
6. With automatic stitching enabled, exported motions enter the existing retargeting/stitching process for the selected character. Otherwise, work with the library/queue manually.
7. Play and inspect facing, hand/foot positions and frame range. Refine if needed before prop animation.

| Parameter | Default / use |
|---|---|
| 选人 — Person selection | Automatic protagonist; use manual or multi-person selection as appropriate |
| 固定机位 — Static camera | On; disable for obvious handheld tracking/camera movement to request moving-camera estimation |
| 脚步贴地修正 — Foot grounding | On; reduce sliding and contact errors |
| HaMeR 手指精修 — Finger refinement | Off; requires supported models/runtime. Do not enable on unsupported CPU/XPU configurations |
| 步数 — Steps | 20 (1–100); higher may be slower, not necessarily more accurate |
| 起帧 — Start frame | 0, on the video's 30 fps time basis |
| 止帧 — End frame | 0 = whole clip; otherwise crop the range |
| 追加到拼接队列 — Append queue | On; off replaces queue |
| 完成后自动拼接 — Auto stitch | On; disable to avoid immediate writing to the target character |

History: click `刷新任务` (Refresh jobs), select a completed job, then `导出选中任务（单人拼接 / 多人同场）` (Export selected job). In manual selection mode, review thumbnails, select people and confirm. Cancellation stops the current workflow; whether backend computation stops immediately depends on the service.

### Multiple actors in a shared scene

Use already synchronized multi-person FlowHMR motion in a shared coordinate frame. The feature does not make two independently generated text motions automatically achieve accurate hugs, collisions or hand contact.

1. Select several target Armatures and click `绑定选中骨架` (Bind selected armatures), or add actor slots.
2. Set the motion file and source skeleton index for each slot. For multiple skeletons in one FBX, use indices such as 0 and 1.
3. Set start frame, uniform scale reference and spacing adjustments.
4. Click `一键生成多人同场互动动画` (Generate multi-actor scene) and inspect spatial relationships.

| Parameter | Default |
|---|---|
| 每角色手臂外展 — Arm clearance per actor | 6°; start lower for ordinary characters if appropriate |
| 源骨架序号 — Source skeleton index | 0 |
| 人物间距微调 — Actor spacing | 0 cm; positive separates, negative brings actors closer |
| 多人起始帧 — Start frame | 1 |
| 缩放基准 — Scale reference | Mean character height; optionally follow actor 1 |

Arm clearance and spacing are geometric heuristics, not full collision simulation or exact handshake solving.

## 10 Text-to-motion (HY-Motion)

### Single clip

In `2. 文字直出长动捕`, choose `单段真动捕生成` (Single motion clip). Select the target skeleton, enter Chinese or English text, set duration and seed, then generate. Start with a short English prompt such as `A person walks forward for two steps.` A single English prompt can go directly to HY-Motion without a remote LLM key; Chinese translation/planning requires the configured LLM.

### Long cinematic action

Choose `电影长剧情自动拆段` (Automatically segment a long story). Enter a continuous action for one actor, e.g. “Walk forward, stop, wave with the right hand, turn around and leave.” DeepSeek divides the story into English action prompts; the selected HY-Motion backend generates them. Generated 30 fps SMPL-H motions are cached as `.hymotion.json` and passed to stitching.

| Parameter | Default / purpose |
|---|---|
| 模式 — Mode | Long story segmentation |
| 参考段长/动作时长 — Reference duration | 4.5 s; UI range 1–11 s; director may adjust segment duration |
| 最多拆段数 — Max segments | 3 (1–8) |
| 随机种子 — Seed | 0 random; positive fixed for cache reuse; outputs need not match across backends |
| 防穿模外展 — Arm clearance | 8° shared with stitching; adjust to character proportions |
| 生成后自动拼接 — Auto stitch | On; select target Armature first |
| 追加到队列 — Append queue | On; off backs up and replaces existing queue |

Change the seed, prompt or clips if dissatisfied. Cached clips can be reused. LLM skeletal refinement differs from true HY-Motion generation. HY-Motion generates character motion, not prop motion; solve props afterward. Cancelling the local generation wait in Blender may leave computation running; use the corresponding console to stop your own task if needed.

## 11 Motion library, retargeting and stitching

Open `3. 电影长动作无缝拼接 (动作库/队列)`. Scan a directory containing FBX, BVH or the generated `.hymotion.json` files, or manually add supported clips.

| Control | Purpose |
|---|---|
| 扫描 — Scan | Scan motion library |
| 全部推荐片段入队 — Queue recommended clips | Add recommended files |
| 手动选文件 — Select files | Add one or more supported files |
| AI排片 — AI clip director | Select/order library clips with an LLM, not generate new motion |
| 队列上移/下移 — Move up/down | Change playback order |
| 复制/删除/清空 — Duplicate/remove/clear | Edit queue, not delete source files |
| 裁头、裁尾 — Trim start/end | 0 frames each by default; 0 preserves boundaries |
| 倍速 — Speed | 1.0; higher speeds up, lower slows down |
| 过渡方式 — Transition | Smart stitching by default; phase-matched crossfade and dynamics-aware bridge also available |
| 过渡帧 — Transition frames | 10 by default; adjust to frame rate and poses |
| 自动接续位置 — Position chaining | On; next clip XY starts at previous clip's end |
| 自动对齐朝向 — Facing alignment | On; align next clip orientation |
| 起始帧 — Start frame | 1 |
| 手臂防穿模外展 — Arm clearance | 8°; not mesh collision detection |
| 接缝防穿地贴合 — Seam ground correction | On |
| 从角色当前位置起步 — Start at current position | Off; enable to begin from target's current position |

Crossfade overlaps the adjacent clips and blends poses, useful for similar boundaries. The transition bridge preserves both clip boundaries and inserts a transition, useful for larger pose differences. Inspect seams, foot contact, root movement and orientation. Excessive overlap can remove important gestures.

Example: video-captured walk → text-generated wave → existing FBX turn. Arrange the three clips, select the target Armature and click `一键无缝拼接生成长动作` (Generate stitched long motion). Plan props only after character motion is finalized.

## 12 Local skeletal refinement and simple motion

Open `4. AI 骨骼局部精修 & 简单动作`. Object Mode can identify selected armatures/skinned characters. Pose Mode permits explicit bone selection. Verify the target and frame range; use a project copy.

### Local operations (no API)

| Control | Use |
|---|---|
| 脚底贴地校正 — Foot grounding | Attempt to correct foot/ground relationship in target range |
| 平滑去抖 — De-jitter | Quaternion curve smoothing, default strength 0.60; lower for subtle jitter |
| 局部防穿模 — Arm clearance | Left/right/both arms; default 12°; positive outward, negative inward |

These operations modify bones within the specified range; they neither rerun video mocap nor detect arbitrary mesh collisions.

### AI refinement and new simple motion

| Setting | Purpose |
|---|---|
| 目标帧区间 — Frame range | Default 1–48; scene range or current frame +24/+48/+96 shortcuts |
| 部位遮罩 — Body mask | AUTO or specified body region |
| 首尾过渡帧 — Boundary fade | 8 frames by default |
| 骨骼 AI 模式 — Skeletal AI mode | Local refinement by default; alternatively generate new simple skeletal motion |
| 多行 / Text — Prompt input | Inline short prompt or Text datablock for complex prompt |
| 填入示例 — Examples | Built-in wave, breathing, nod, finger snap or repair templates |
| 写入模式 — Apply mode | Simple motion: replace existing range, merge or append; back up before replacing |
| 长动作自动分段 — Auto chunk | On for simple motion; 96-frame default chunk span |
| 生成后自动 K 帧 — Auto keyframe | On; off returns JSON for review and manual apply |
| 完成后跳回起始帧 — Jump to start | Off |
| 连续对话微调 — Conversation refinement | On; start new refinement, continue or clear history |
| 查看/改JSON、应用JSON — Inspect/edit/apply JSON | Review and apply generated result |
| 清除范围关键帧（X）— Clear range keys | Deletes keys in target channels; use carefully |

Advanced skeleton recognition defaults: include selected armatures in Object Mode, skip finger/end helper bones, protect FK bone integrity, enable finger gestures and read existing motion summaries. Finger gesture generation is an original simple-motion/refinement feature, not automatic per-finger prop grasp optimization. When motion summaries are read, selected bone and motion data may be sent to the configured LLM; consider privacy.

Example: for harmonica playing at frames 40–80, select the right-arm region and request “Preserve the legs and body rhythm; move the right wrist slightly closer to the mouth, with a naturally bent elbow.” Inspect and apply. Replan the prop after refining character motion.

## 13 Universal Prop Studio: controls and examples

This section documents the 3.3.0 prop engine retained in 4.2.0.

### Minimal workflow

1. Import the character and prop: File → Import → glTF 2.0 for GLB, FBX for FBX.
2. Play the existing character motion and check that it contains the required performance. A rigged static character alone has no motion.
3. In Object Mode select the Armature and a separate rigid prop root. Click `从选中对象绑定` (Bind selected objects), or assign both in the panel.
4. Click `使用角色动作 / 场景范围` (Use character Action / scene range). An active single Action supplies its range; active NLA uses the scene range. Manual start/end are also available.
5. Enter prop semantics (e.g. sword, harmonica, basketball, phone) and optionally a motion description. Usually leave template and geometry mode on Auto.
6. Enable `替身模型` (Surrogate model) only when geometry differs from the intended role (e.g. a harmonica used as a ball).
7. Preview and check contact sockets, save overrides or calibrate the full pose when necessary.
8. Click `本地检测接触 / 生成计划` (Local contact detection / plan) or `AI 文本导演` (AI director) for complex sequences.
9. Inspect stages and frames, then click `烘焙道具动作（独立 Action）` (Bake prop Action). Play and verify.

The prop must be a separate Mesh, Curve or Empty root with mesh children; dribbling requires a mesh. The root cannot have a parent, active constraints, active NLA/drivers, nonzero Delta Transform or negative scale. If necessary use Alt+P → Clear Parent and Keep Transformation on the prop, not the character skeleton. Handle props individually. Replan and rebake after changes to character motion, timing, ground or dimensions.

### Binding and frame range

| Control | Purpose |
|---|---|
| 角色骨架 — Character | Select Armature, not skinned Mesh |
| 道具 / 根对象 — Prop/root | Independent rigid root |
| 主手 / 口袋侧 — Primary hand/pocket side | Right hand default; auto dribble hand may override |
| 起始帧 / 结束帧 — Start/end | Default 1–120; use actual motion, maximum 6001 frames per bake |
| 使用角色动作 / 场景范围 — Sync range | Fill automatically, then adjust if needed |

### Semantics, scale and trajectory

| Control | Default | Description |
|---|---:|---|
| 道具语义（实际用途）— Prop semantics | Blank | Intended object; if blank infer geometry type from description, template or object name |
| 替身模型 — Surrogate | Off | Use one geometry for a different role; not real structure recognition |
| 道具动作描述 — Motion description | Blank | Grab, place, fly, receive etc.; specify complex actions |
| 动作模板 — Template | Auto | Select an explicit mode if needed |
| 几何分析类型 — Geometry type | Auto | Sword/blade, harmonica, tool, vessel, phone/book, ball, generic rigid object |
| 自动适配模型尺寸 — Auto scale | On | Scale longest reference dimension by character height; disable if already correctly sized |
| 长度 / 身高（0=预设）— Length/height | 0 | 0 uses semantic preset; 0.6 is 60% of height, not meters |
| 接触过渡帧 — Contact blend | 6 | Blend before target contact; 0 snaps; long blends may move too early. Dribble has its own solver |
| 场景目标 A/B — Scene targets | Blank | Pickup/place location or custom external/body anchor |
| 悬浮前向距离 / 身高 — Hover distance | 0.220 | Forward offset from primary hand in character direction, 22% height |
| 悬浮高度 / 身高 — Hover height | 0.100 | Upward offset from hand, 10% height; negative allowed |
| 旋转圈数 — Spin turns | 1 | Local hover/throw rotation; integer turns for throw end orientation; AI plan can set values |
| 悬浮轨迹平滑半径（帧）— Hover smoothing | 2 | 0 none, 2 default, 4–6 stronger; hover position only |
| 本地检测接触 / 生成计划 — Local plan | — | Estimate events/contact timing offline |
| AI 文本导演（仅生成阶段计划）— AI director | — | LLM returns constrained event JSON using prompt, sampled motion and geometric evidence; not per-frame positions |
| 文本 / 读取 — Text export/read | — | Inspect, edit and import plan in Blender Text Editor |
| 烘焙道具动作（独立 Action）— Bake | — | Calculate and write per-frame prop keys |
| 恢复道具上一个 Action — Restore previous | — | Restore prior Action or original transform if no previous animation; new Action remains |

Default length/height presets: sword 0.60, harmonica 0.075, long-handled tool 0.30, vessel 0.13, phone/book 0.10, ball 0.14, generic 0.15. These are animation presets, not physical measurements. Cartoon characters such as Nailong have different proportions from humans; adjust to the shot.

### Motion templates

| Chinese template / English meaning | Use |
|---|---|
| 自动识别描述 — Auto | Limited local semantic rules; ball also attempts repeated push-cycle detection |
| 持续手持 / 挥剑 — Hold/swing | Track hand position and rotation throughout |
| 从口袋取出 — Retrieve | Move from body storage anchor to hand |
| 掏出并吹奏 / 手到嘴 — Retrieve and use mouth | Storage → hand → mouth → leave, optionally return |
| 凌空随手 / 御剑 — Hover | Hand-driven suspended motion and spin |
| 抛出并接住 — Throw/catch | Arc between release and receive endpoints |
| 篮球运球 / 地面反弹 — Dribble | Repeated single-hand push, release, ground contact, bounce, receive |
| 双手持物 — Two-hand hold | Preserve primary grip, rotate toward secondary grip and report residual error |
| 左右手交接 — Hand transfer | Estimate handoff based on hand proximity |
| 拿起 / 放置 — Pick/place | Scene targets A/B |
| 喝水 / 进食 / 使用嘴部 — Drink/eat | Hand-to-mouth |
| 耳边使用 / 打电话 — Phone/ear | Hand-to-ear |
| 佩戴到头部 — Wear | Hand-to-head |

Local Auto is not unrestricted natural-language reasoning. An object name alone does not always establish an interaction; complex motions usually need a description, explicit template or edited plan. Dribbling additionally detects repeated motion cycles.

### Contact sockets and geometric recognition

`预览 / 刷新道具接触点` (Preview/refresh sockets) creates child Empty markers on the prop.

| Socket ID | Meaning |
|---|---|
| `GRIP_R` / `GRIP_L` | Right/left grip |
| `USE` | Functional contact, e.g. mouthpiece, cup rim, working tip |
| `BASE` | Bottom reference for placement |
| `CENTER` | Geometric center reference |
| `CUSTOM_A` / `CUSTOM_B` | User-defined point |

Preview → select and move a marker → select the same socket in the panel → save its marker position. Alternatively place the 3D Cursor and use `用 3D 光标保存接触点` (Save socket from 3D Cursor). To show a custom marker, select its ID then refresh. Reset an override to recalculate; hide only hides the markers. Refresh overwrites unsaved edits. Positions are saved in object-local coordinates, per model and semantic role, in the project.

For a real sword the solver estimates the guard and handle using the principal axis and cross-section widths. In prior offline tests the sample sword's guard was estimated at 27.5% of length from the handle end, the grip at 17.0%, and guard-width contrast at 3.539; it passed the geometry threshold. A harmonica treated as a real sword failed. Unusual blades or swords without obvious guards need a manually verified grip. A two-hand sword requires two distinct handle points.

### Advanced anchors, pose calibration and IK

| Control | Default / purpose |
|---|---|
| 嘴部覆盖锚点 / 口袋覆盖锚点 — Mouth/pocket override | Empty following head or hips replaces estimated position |
| 光标→嘴部 / 光标→口袋 — Cursor to mouth/pocket | Create head/hip bone-parented Empty at cursor |
| 自定义骨骼名称；骨骼→目标 A/B — Bone target | Exact bone name; create moving target at cursor |
| 耳侧横向 / 身高 — Ear lateral | 0.055 |
| 耳侧高度 / 身高 — Ear height | 0.060 |
| 嘴部前移 / 身高 — Mouth forward | 0.055 |
| 嘴部上移 / 身高 — Mouth up | 0.025 |
| 口袋侧移 / 身高 — Pocket lateral | 0.100 |
| 口袋前移 / 身高 — Pocket forward | 0.055 |
| 口袋上移 / 身高 — Pocket up | -0.065 |
| 掌心位置（腕到指根比例）— Palm position | 0.65, wrist-to-middle-finger-base interpolation with finger bones |
| 无指骨时掌心偏移 / 身高 — Palm fallback | 0.035 |
| 记录状态 / 记录当前道具姿态 — Record pose | Convert current world pose to relative body/scene-anchor matrix, saving position, orientation and scale |
| 清除当前状态校准 — Clear calibration | Remove selected state's record |
| 嘴部接触时修正主手腕 — Mouth wrist IK | Off by default; attempts two-bone IK with compatible FK arms, not full-body/two-hand IK |
| 移除本插件手腕修正 — Remove wrist repair | Remove plugin-added targets/constraints, not original Action |

For a large-headed, short-armed cartoon character such as Nailong, place and orient the 3D Cursor at the lips and use `光标→嘴部`. A “pocket” can be a virtual body storage point or scene target. Position it to match the actual performance. Keep prop scale consistent across calibrations. Manual socket overrides take precedence over corresponding AUTO full-pose calibration. If orientation is still wrong, clear the socket override and record a full pose, or edit the plan's `rotation_deg`.

### Six practical examples

Each example assumes the character already has the relevant motion; a description cannot create missing character performance through Prop Studio.

#### 1. Swinging a sword

Semantics: sword (`宝剑`); Surrogate off; Hold/swing template. Description: “Hold the sword by its handle in the right hand and swing it, keeping the handle in the palm.” Preview `GRIP_R`, check, plan locally and bake. If blade direction is wrong, position it correctly and record the right-hand pose.

#### 2. Telekinetic sword

Semantics: sword; Hover template. Try distance 0.30, height 0.15, 2 spin turns and smoothing radius 3. Use local planning for pure hovering. For hold → release → spin → return to the other hand, use AI director or explicit JSON stages. Verify receiving endpoints.

#### 3. Cartoon character playing harmonica

Semantics: harmonica (`口琴`); Retrieve and use mouth template. Prompt: “Take the harmonica from the right-side storage point, lift it to the mouth horizontally, play, then put it back.” Set mouth and storage anchors first; preview grip and `USE`, plan and bake. Check lip and grip contact; try optional mouth IK only if appropriate.

#### 4. Pick up and place a box

Create an Empty at the correct surface position on each table (Shift+A → Empty → Plain Axes), assign A and B. Semantics: box; Pick/place template. Prompt: “Pick up the box from table A and place it on table B.” Do not use table object origins in place of actual surface contact positions. Character motion must reach both targets.

#### 5. Continuous basketball dribbling

Semantics: basketball (`篮球`); description can be blank; Template and Geometry Auto. Auto hand and estimated horizontal ground enabled by default; length/height 0 uses preset 0.14.

The plan displays release → bounce → catch frames. Auto requires at least two credible complete cycles. Explicit Dribble mode or a dribbling description can accept one. A ball label without enough credible cycles produces a notice and a temporary hold plan; explicit dribble detection failure reports an error.

The solver uses the actual mesh's upper/lower bounds and a fixed rotation to build a hand-to-ground bounce. Horizontal displacement follows release/receive positions. Outside complete cycles the prop follows the hand. This is not rigid-body simulation.

| Dribble control | Default / meaning |
|---|---|
| 自动识别运球手 — Auto hand | On; compares both hands' cycle count/quality; off uses primary hand |
| 运球地面 — Ground | Auto from low foot positions; near zero uses Z=0 |
| 指定世界 Z — World Z | 0.0; manually adjustable |
| 地面对象 / Empty — Ground object | Static horizontal mesh's highest world Z or Empty origin Z |
| 最小手部摆幅 / 身高 — Minimum amplitude | 0.035; lower may detect subtle gestures or more false positives |
| 掌面向下偏移 / 身高 — Palm surface offset | 0.006; refine estimated hand-surface height |

If the ball is too large, the hand too low, or the floor wrong, adjust dimensions and ground first. High-speed motions may require effective gravity adjustment to fit observed timing, not strict physical dynamics.

#### 6. One harmonica as multiple surrogate objects

Enable Surrogate, change role/description, and choose the appropriate mode: phone → ear, cup → mouth, ball → two hands or dribble, hat → head. Geometry remains a harmonica; contact is estimated from actual mesh. Semantic size presets may change unless Auto scale is disabled. Surrogate tests do not prove true cup-handle, sword-hilt or spherical collision accuracy.

### Advanced JSON editing

Export the plan to Blender Text Editor, edit it, select the Text datablock and read it back before baking. Frame values below are illustrative and must match your real animation.

Harmonica example, frames 1–120:

```json
{
  "summary": "Retrieve, play and return",
  "phases": [
    {"frame": 1, "state": "POCKET"},
    {"frame": 24, "state": "RIGHT_HAND", "blend": 3},
    {"frame": 48, "state": "MOUTH", "blend": 8},
    {"frame": 90, "state": "RIGHT_HAND", "blend": 6},
    {"frame": 118, "state": "POCKET", "blend": 5}
  ]
}
```

States: `RIGHT_HAND`, `LEFT_HAND`, `BOTH_HANDS`, `MOUTH`, `POCKET`, `HEAD`, `EAR`, `CHEST`, `BACK`, `BODY`, `TARGET_A`, `TARGET_B`, `WORLD`, `HOVER`, `FLIGHT`. `HAND` aliases the primary hand. The first stage must start at the selected start frame. Frames strictly increase; ordinary plans allow up to 64 stages.

- `socket`: `AUTO`, `GRIP_R`, `GRIP_L`, `USE`, `BASE`, `CENTER`, saved `CUSTOM_A` or `CUSTOM_B`.
- `offset`: `[x,y,z]` in local anchor coordinates as fractions of character height; `rotation_deg`: local XYZ Euler degrees.
- `freeze`: freeze body/scene target at the stage start.
- `HOVER`: `distance`, `height`, `side`, `gain`, `turns`, `spin_axis`; X is estimated prop long axis.
- `FLIGHT`: `arc`, `turns`, `spin_axis`; requires preceding/following endpoints, integer turns, no consecutive FLIGHT or terminal FLIGHT.
- `BOTH_HANDS`: two distinct grip points; no additional `offset`, `rotation_deg` or `freeze`.

Dribble example, frames 1–60:

```json
{
  "summary": "Three right-hand dribbles",
  "dribble": {
    "hand": "RIGHT_HAND",
    "cycles": [
      {"release": 3, "bounce": 10, "catch": 17},
      {"release": 21, "bounce": 28, "catch": 35},
      {"release": 39, "bounce": 46, "catch": 53}
    ]
  }
}
```

Each cycle requires release < bounce < catch. Cycles must not overlap. All values are absolute integer frames inside the selected range; up to 1000 cycles.

### Prop troubleshooting

| Symptom | Resolution |
|---|---|
| N panel missing | Ensure correct archive for Blender (3.6–4.1 legacy, 4.2+ extension) and enable add-on; 3D Viewport → N → AI 动画 |
| Plan created but prop static | Click Bake; check actual character motion/range |
| Cannot bind prop | Use independent root; inspect parent, constraints, drivers, NLA, Delta Transform |
| Sword gripped at wrong location | Preview GRIP_R/L, move and save; clear conflicting override and record full pose if needed |
| Harmonica far from mouth | Calibrate mouth Empty, dimensions and USE; verify hand approaches lips |
| Ball follows hand continuously | Check template/description, two complete cycles in Auto; choose explicit Dribble and check amplitude |
| Ball floats or penetrates floor | Check ground Z, mesh/Empty reference and original transform/scale; horizontal floor only |
| Ball separates or overlaps hand | Review release/catch, palm offset, scale; extreme motions may require manual event edits |
| AI call fails | Check service URL, network permission, key and quota; local prop planning needs no API |
| Prop out of sync after motion edit | Re-sample, plan and rebake |
| Cannot rebake after mouth IK | Remove plugin wrist repair first |
| Prop unexpectedly resized | Disable Auto scale or set ratio; inspect saved calibration scale |
| Undo result | Restore previous prop Action or use Blender undo |

## 14 Troubleshooting, privacy and limitations

| Problem | Suggested action |
|---|---|
| Setup will not launch | Extract all files, verify origin/permissions, or install inner ZIP manually |
| Blender install fails | Quit Blender, verify version/architecture/path, review logs, choose correct archive |
| Model download fails | Check disk, network, upstream asset names, licenses/auth; preserve existing weights and retry |
| API fails or lacks balance | Check your key, model ID, URL, online access and quota |
| Local connection fails | Start correct console and check ports 7861/8188/60551 and conflicts |
| Local generation OOM/stalls | Close other memory-heavy programs; try Lite, short clip, single sample; return to cloud if unavailable |
| Mac cannot launch FlowHMR.exe | Expected platform limitation; browser demo or existing FBX |
| Mocap succeeds but character does not animate | Check Armature selection, exported files, retargeting and auto-stitch settings |
| Prop drifts after character edits | Replan and rebake |
| Stop local inference | Cancelling Blender's wait may not stop backend; inspect its console and stop your own task if needed |

**Privacy and licensing:** Never put personal credentials in releases, public logs or shared projects. Remote services can receive user-selected prompts, motion features or video. Upload only when you consent. Third-party model and software licenses apply separately; obtain authorization for SMPL-H/MANO. The source package retains the original GPL-3.0-or-later declaration. Confirm redistribution rights before public release.

**Feature boundaries:** The rigid-prop engine does not include generic video prop 6DoF tracking, mesh semantic segmentation, full finger grasp optimization, full-body/two-hand IK, arbitrary collisions, articulated props, cloth or fluids. Dribbling is currently single-hand timing on a horizontal plane with fixed prop rotation, not full rigid-body physics. Review/calibrate uncertain contacts. Text descriptions cannot repair missing character performance by themselves.

**Validation:** The previous release preparation included Python syntax, five local regression tests (synthetic dribble, plan validation, mocked HTTP bridge/cache, URL policy and RNA property annotations), macOS shell syntax, ZIP and SHA256 checks. This documentation revision does not change the animation engine and does not constitute successful real Windows/macOS installation, testing across Blender versions, real FlowHMR/HY-Motion inference or character/prop baking. GitHub Actions results are only valid once the workflows actually run.

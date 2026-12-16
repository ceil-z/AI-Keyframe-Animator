# AI Keyframe Animator 4.4.0 · Unified Motion Studio

> **4.4.0：精简与稳定性修复预览版。** 已彻底移除「通用道具交互 · Universal Prop Studio」，插件聚焦人物动作生成、拼接与精修。新用户仍默认程序化 CPU 并开启文字动作免费锁定，八种文字动作后端全部保留。本版修复 AI 局部精修未打帧骨骼偏移逐帧叠加与欧拉角跳变、拼接/多人同场根骨缺失与 AXIS_ANGLE 烘焙、损坏 `.hymotion.json` 中断流程、SMART 接缝多 1 帧，以及程序化文字动作英文复数表达无法匹配等问题；本地神经模型真实推理仍待验证。 [免费 CPU 指南](docs/FREE_CPU_zh.md)。


**Blender 人物动捕、文字动作、动作拼接与骨骼精修 | Cross-platform preview**

独立 Blender 插件：FlowHMR 视频动作、HY-Motion 文字动作、DeepSeek 文本编排、动作库与重定向、局部精修与简单骨骼动作。

> 4.4.0 为跨平台预览版。安装脚本及本地模型推理尚未在发布者的 Windows/macOS/Blender 实机完整验证。Release 自动化包含回归测试和 Blender 冒烟测试，但实际运行结果以 GitHub Actions 为准。联网配置包不包含 Blender、第三方 EXE、模型权重、个人 API Key 或 SMPL-H/MANO 授权文件。

[English](README.md) | **简体中文**

[完整中文手册](docs/USER_GUIDE_zh.md) · [Complete English guide](docs/USER_GUIDE_en.md) · [中文发布指南](docs/PUBLISH_zh.md) · [Publishing guide](docs/PUBLISH_en.md)


## 4.4.0 更新：精简与稳定性修复

- 彻底移除「通用道具交互 · Universal Prop Studio」模块、面板、操作符和场景设置；插件聚焦 0–4 号面板：后端中心、FlowHMR 视频动捕、HY-Motion 文字动作、动作库/拼接、骨骼局部精修。
- 修复 AI 局部精修：未打关键帧骨骼不再逐帧叠加偏移，欧拉角跨 ±180° 保持连续；平滑去抖、手臂外展和脚底贴地共用修复。
- 修复动作库/拼接与多人同场：目标骨架缺少 hips 通道不再报错；AXIS_ANGLE 骨骼按实际旋转模式烘焙；损坏的 `.hymotion.json` 自动跳过并警告；SMART 接缝不再多出 1 帧。
- 程序化文字动作支持 `raises both arms` 等英文复数表达。
- 旧工程中已生成的道具 Action 或道具相关自定义数据会作为普通数据保留，只是不再有对应面板入口。

## 4.2.0 新增：智能拼接与魔搭后端

- 拼接模式：智能无缝拼接（默认）、动力学无损过渡桥、相位匹配交叉淡入淡出。支持接缝支撑脚锁定、自动相位匹配、根骨连续性；实际效果取决于素材和骨架。
- 素材库与长队列可独立折叠、搜索、调整行数；队列无固定段数上限（内存和时间轴仍有限）。垃圾桶默认仅移出列表；可恢复移动源文件，当前打开工程引用受保护，不能检查其他未打开的工程。
- 拼接工程可保存/恢复、导入导出 `.aistitch.json`。成功仅生成一份正式存档；失败保留待生成记录；旧 Action 保留。JSON 仅保存引用，源文件仍须保留。裁头裁尾至少保留两个源帧；修改后重新生成。
- 普通电脑：优先使用程序化 CPU 或尝试 MDM/DiP，另可手动解锁 HF 官方云端或自行部署的魔搭创空间。后者是独立 Gradio 服务，不是魔搭账号 Token 直接调用；填写实际运行 HTTPS 根地址、独立密钥、匹配的模型并测试。部署 ZIP：`AI_Motion_Studio-4.4.0-ModelScope-Deploy.zip`。也可使用 GPU Notebook 手工导出动作。
- HF 配额耗尽时可主动配置魔搭、本机官方或 ComfyUI 为备用；默认关闭，未确认的网络错误不触发备用。启用英文直出可省去 LLM 导演请求。相同生成参数的有效缓存可复用。魔搭亦有额度/费用限制，不承诺无限免费生成。
- 安装向导仍用于原有 Windows/macOS 本地和 HF 配置；魔搭由插件后端中心手动填写。已有配置应用后请核对当前后端，旧独立服务地址/密钥需重新确认，HF 密钥不会自动用于其他服务。


## 下载 / Download

在本仓库的 **Releases** 选择对应系统的 Setup ZIP，完整解压。

| 文件 | 用途 |
|---|---|
| `AI_Keyframe_Animator-4.4.0-Windows-Setup.zip` | Windows 配置向导；FlowHMR-Windows 下载/复用；选择 HY-Motion 后端 |
| `AI_Keyframe_Animator-4.4.0-macOS-Setup.zip` | macOS 配置向导；免费程序化 CPU 优先；Apple Silicon CPU/已有 ComfyUI 本地实验入口 |
| `ai_keyframe_animator-4.4.0-blender42plus.zip` | Blender 4.2+ 扩展，从磁盘安装 |
| `ai_keyframe_animator-4.4.0-legacy36_41.zip` | Blender 3.6–4.1 传统插件，预览支持 |
| `AI_Motion_Studio-4.4.0-ModelScope-Deploy.zip` | 魔搭独立创空间 / Notebook 部署文件 |
| `USER_GUIDE_zh.md` / `USER_GUIDE_en.md` | 可独立下载的完整中英文手册 |
| `SHA256SUMS.txt` | 下载文件的 SHA256 校验值 |

### 兼容性（目标范围，不是全功能认证）

| Blender | 安装类型 | 状态 |
|---|---|---|
| <3.6 | 不支持 | 不安装 |
| 3.6 LTS、4.0、4.1 | Legacy ZIP | 新增安装入口，实验性 |
| 4.2–4.5 | Extension ZIP | 主维护范围，优先 4.5 LTS |
| 5.0–5.x | Extension ZIP | 有新版 Action/ChannelBag 兼容逻辑，需逐版本验证 |
| 更新版本 | 未认证 | 不承诺兼容 |

CI 计划自动检查 3.6.23、4.4.03、4.5.14、5.0.1 的 Linux Blender 注册和对象 Action；Windows x64、macOS 的 4.5.14 进行同类测试。不是全模型 GPU 验证。Linux 暂仅提供手工安装 ZIP 和手动启动后端。Windows ARM 及 Mac Intel 不承诺第三方本地推理可用。

## Windows 快速配置

1. 安装 Blender（推荐 4.5 LTS），关闭 Blender，完整解压 Windows Setup ZIP。
2. 双击 `Setup.cmd`。回车默认进入快速配置：检测电脑 → 保留已有后端（新用户默认程序化 CPU）→ 可选下载/绑定 FlowHMR.exe → 自动判断 Blender 版本并安装对应 ZIP。
3. 按提示确认目标 Blender 路径、下载及安装。可用菜单 12 选择另一个 Blender。
4. 打开 Blender，N → AI 动画 → 0. 安装向导 / 后端中心。本地锁定下不需 DeepSeek/HF 密钥；需云端服务时先核对费用并手动解锁，再填本人凭据。在系统偏好中允许必要的网络访问。
5. FlowHMR 第一次必须在其界面选择运行环境、下载公开模型、取得 SMPL-H/MANO 授权模型，并开启 MCP；随后在插件中测试连接。
6. 先测试 2–3 秒英文动作、短视频、动作拼接和局部精修，再进入生产使用。

Windows 菜单：1 硬件检测；2 云端；3 FlowHMR；4 官方 CUDA；5 CPU 实验；6 ComfyUI 低内存实验；7 安装插件；8 启动后端；9 安装目录；10 模型目录；11 快速配置；12 更换 Blender；13 免费程序化 CPU；0 退出。脚本目录在 `%LOCALAPPDATA%\\AIKeyframeAnimator`。脚本仅使用进程级 PowerShell 执行策略，不修改全局策略。

FlowHMR-Windows 面向 Windows x64。若已有 FlowHMR，输入现有 `FlowHMR.exe`，不重复下载安装。默认 MCP `http://127.0.0.1:60551/mcp`。不要向公网暴露 MCP。

## macOS 快速配置

1. 安装符合芯片架构的 Blender，推荐 4.5 LTS（检查 Blender 对当前 macOS/Intel 芯片的支持）。关闭所有 Blender 窗口。
2. 用归档工具完整解压 macOS Setup ZIP，双击 `Setup.command`。若系统未将其识别为可执行脚本，先在 Terminal 中进入解压目录，执行 `bash ./Setup.command`。不需要绕过 Gatekeeper 或关闭系统安全设置。
3. 默认检测 `/Applications/Blender.app` 或用户 Applications；也可输入其他 Blender.app 或实际 executable。
4. 回车执行快速配置（默认程序化 CPU），自动选择传统插件或扩展 ZIP。按提示确认。
5. Blender 的 N → AI 动画 → 后端中心选择本机后端生成短动作；云端需手动解锁并配置凭据。

macOS 菜单：1 硬件/状态；2 云端；3 打开 FlowHMR 上游项目（其中有官方浏览器演示）；4 官方 CPU 本地实验（Apple Silicon，需已有 Python 3.10、Git、Git LFS）；5 集成到已有 ComfyUI 源码环境（需已有 ComfyUI 和它的 Python）；6 安装/更新插件；7 启动本地后端；8 更改模型目录；9 选择其他 Blender；10 免费程序化 CPU；0 退出。脚本和配置在 `~/Library/Application Support/AIKeyframeAnimator`。
Mac 向导为英文命令行，中英文完整手册可离线查看。不是已签名/notarized 的 .app 或 .pkg。

**Mac 视频动捕：** 没有将 Windows EXE 包装成 Mac 程序，也没有将原始 FlowHMR Web API 假装成 MCP。使用 [FlowHMR 上游](https://github.com/flowhmr/flowhmr) 提供的网页演示生成 FBX（用户自行决定是否上传视频），下载后进入动作库导入；或者使用已经在其他环境生成的 FBX。直接 MCP 仅适用于接口兼容且输入/导出路径对双方可用的服务。当前未实现跨机视频文件上传和自动下载的通用桥接。

## 运行后端与硬件建议

| 条件 | 文字动作 | 视频动作 |
|---|---|---|
| Windows 普通 CPU/核显 | 程序化 CPU；MDM/DiP CPU 实验 | FlowHMR 桌面按实际后端支持 |
| Windows NVIDIA 6–16 GB | 云端 / ComfyUI Lite 实验 | FlowHMR CUDA |
| Windows NVIDIA 24 GB | 官方 Lite 试用 | FlowHMR CUDA |
| Windows NVIDIA ≥26 GB | 官方 Standard/Lite | FlowHMR CUDA |
| Windows Intel Arc / AMD | 免费程序化 CPU 优先；ComfyUI XPU/ROCm 实验 | FlowHMR 对应实验/支持后端 |
| Apple Silicon Mac | 程序化 CPU；MDM/DiP、已有 ComfyUI MPS 实验 | 上游网页或导入 FBX |
| Intel Mac | 免费程序化 CPU 优先；外部已验证服务 | 上游网页或导入 FBX |

HY-Motion 官方模型显存门槛不含可选提示词优化模块；共享内存不是独立显存。ComfyUI 使用 GGUF 编码器并不等于保证低内存或 MPS/XPU 算子兼容。官方本机桥接当前仅实现 CUDA 和 CPU；Mac MPS 路径经现有 ComfyUI 尝试，不保证成功。Windows 本地模式可能自动安装 Python/Git/7-Zip；Mac 实验本地模式需要预装对应工具。模型及运行环境可能占数十 GB；自行核对磁盘和许可。

DeepSeek 可以保持云端，不必在本机部署。云端 API 仍受费用与配额限制。本地推理不消耗 HF GPU 额度，但首次安装需下载权重。默认不自动切换；仅在明确 HF 配额不足且用户已启用并配置备用时切换。

## 手工安装 / Manual installation

4.2+：编辑 → 偏好设置 → 获取扩展 → 从磁盘安装，选择 `blender42plus.zip`。
3.6–4.1：编辑 → 偏好设置 → 插件 → 安装，选择 `legacy36_41.zip`，启用 AI Keyframe Animator。
不要直接安装外层 Setup ZIP；不要同时启用旧 Legacy 与 Extension 的重复副本。安装前备份 .blend 和用户偏好。

完整安装、部署、全部面板参数及故障排查见 [中文手册](docs/USER_GUIDE_zh.md) 或 [English guide](docs/USER_GUIDE_en.md)（Release 包中均在根目录）。核心工作流：人物生成/导入 → 重定向及拼接 → 局部精修与简单骨骼动作。

默认本地服务：官方桥接 `127.0.0.1:7861`，ComfyUI `127.0.0.1:8188`，FlowHMR `127.0.0.1:60551/mcp`。API Key 由各用户在 Blender 偏好设置输入。配置脚本不需要用户分享 Token。

## 开发与发布

源码目录 `addon/ai_keyframe_animator/`；本地桥接 `runtime/`；安装器 `setup/`；自动化 `.github/workflows/release.yml`。
Python 3.11+：`python -m pip install numpy scipy`，`python -m unittest discover -s tests -p "test_*.py"`，`python scripts/build_release.py`。
版本由 `VERSION` 和 manifest 等共同维护。推送匹配版本的 `v4.4.0` tag 后，Actions 在所设回归/冒烟测试全部通过时生成 5 个 ZIP、中英文完整手册和 SHA256 文件，并使用 GitHub 自带 token 创建预发布 Release。失败不自动发布；先修复 CI。尚未远程执行。

许可、上游模型限制见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 [LICENSE](LICENSE)。发布前确认原代码的再分发权利。安全报告见 [SECURITY.md](SECURITY.md)。

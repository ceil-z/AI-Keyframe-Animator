# 4.1.0 · Cross-platform preview / 跨平台预览版

## 简体中文

**下载：** Windows 用户选择 `Windows-Setup.zip`，Mac 用户选择 `macOS-Setup.zip`，完整解压并关闭 Blender 后运行 Setup.cmd 或 Setup.command。回车进入快速配置，自动检测 Blender 版本并安装对应插件。已有后端者可使用 4.2+ 扩展 ZIP，或实验性的 3.6–4.1 Legacy ZIP。

**功能：** FlowHMR 视频动捕、HY-Motion 文字动作、DeepSeek 文本导演、动作库、重定向与拼接、骨骼精修、刚性道具交互、剑柄识别及单手篮球运球。

**新增：** Windows/macOS 配置入口、Blender 版本分流、多后端管理、自动 Release 工作流、完整中英文 README 与手册。两个 Setup 包均包含两个语言版本；也可单独下载 USER_GUIDE_zh.md / USER_GUIDE_en.md。英文手册对照中文界面控件，不表示已完成插件 UI 英文化。

**限制：** 预览版，联网引导安装，不含 Blender、第三方 EXE、模型权重、个人 Key 或 SMPL-H/MANO 授权文件。Mac 不原生运行 Windows FlowHMR；采用上游网页/FBX 导入。Apple Silicon CPU/MPS、Windows XPU/ROCm/CPU、Legacy 与 5.x 需实际验证。CI 不覆盖完整模型推理。安装前备份工程，先用短动作验收。请核对 SHA256SUMS.txt 和第三方许可。

## English

**Download:** Choose `Windows-Setup.zip` or `macOS-Setup.zip`, extract everything, quit Blender and run Setup.cmd or Setup.command. Press Enter for quick configuration and version-aware installation. If your backends are already installed, use the Blender 4.2+ extension ZIP or experimental 3.6–4.1 legacy ZIP.

**Features:** FlowHMR video mocap, HY-Motion text motion, DeepSeek direction, motion library, retargeting and stitching, skeletal refinement, rigid-prop contacts, sword grip recognition and single-hand basketball dribbling.

**New:** Windows/macOS setup entry points, version-aware packaging, backend management, automated Release workflow, complete Chinese/English README files and manuals. Both Setup archives contain both languages; standalone USER_GUIDE_zh.md and USER_GUIDE_en.md are also provided. The English guide maps Chinese UI controls to English descriptions; the add-on UI is not fully localized.

**Limitations:** Preview online bootstrap, not an offline runtime. Blender, external executables, weights, personal keys and licensed SMPL-H/MANO assets are not bundled. Mac does not natively run FlowHMR-Windows; use the upstream browser/FBX route. Apple Silicon CPU/MPS, Windows XPU/ROCm/CPU, legacy and 5.x compatibility require real testing. CI does not run full model inference. Back up projects and test short clips. Verify SHA256SUMS.txt and third-party licenses.

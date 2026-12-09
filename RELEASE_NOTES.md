# AI Keyframe Animator v4.2.2 — Unified Motion Studio (Preview)

**4.2.2：统一多后端预览版。** 新用户默认程序化 CPU，并开启文字动作免费锁定。八种后端全部保留；锁定允许程序化、MDM、DiP、本机 HY-Motion 桥接及 ComfyUI（仅 HTTP loopback），强制英文直出（程序化支持中文），禁用导演 API 和远程备用。云端/自定义服务须用户手动解锁；应用安装配置不自动解锁。独立服务内部是否访问云端仍由用户负责。MDM/DiP 和所有本地神经模型均需单独准备依赖与权重，真实推理仍待验证。

**4.2.2: unified multi-backend preview.** New users default to procedural CPU and the text-motion no-cloud-cost lock. All eight backends remain available. The lock permits procedural CPU, MDM, DiP and loopback-only local HY-Motion/ComfyUI; it skips the director API, uses direct English prompts (procedural supports Chinese) and blocks remote fallbacks. Cloud/custom service use requires explicit manual unlocking; applying setup profiles never unlocks access. Independent services may themselves contact external providers. All neural models require separate dependencies and weights; real inference remains unverified.

- Retains FlowHMR, HY-Motion CUDA/CPU and ComfyUI installers, Smart Stitching, motion libraries, editable projects, retargeting and prop interaction.
- Retains Windows/macOS setup and Blender extension/legacy archives.
- No bundled model weights; no automatic cloud unlocking. ModelScope deployment remains optional and may incur fees.
- Python tests and archive checks only; no real model inference, Blender runtime or end-to-end OS setup validation.

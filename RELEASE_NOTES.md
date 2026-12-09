# AI Keyframe Animator v4.2.0 — Unified Motion Studio (Preview)

Integration of 3.3.6 features with the 4.1.0 cross-platform GitHub distribution. / 合并最新动作引擎与跨平台 GitHub 发布体系。

- Smart stitching, phase-matched crossfade and dynamics-aware bridge / 三种拼接算法
- Collapsible searchable library and long queue, recoverable removal / 折叠搜索、长队列、素材回收
- Editable recipes and one archive per successful bake / 可编辑方案、成功拼接单份存档
- ModelScope Studio and GPU Notebook deployment, optional authorized HF-quota fallback, direct English and cache / 魔搭部署、授权备用、英文直出及缓存
- Existing Windows/macOS setup wizard, Blender 4.2+ extension, experimental Blender 3.6–4.1 legacy build / 保留跨平台安装

Download the matching Setup ZIP or install the appropriate add-on ZIP. For ModelScope, use the dedicated deployment ZIP; bring your own authorized compute. No models, API keys or third-party executables are included. See both guides and SHA256SUMS.txt.

This is a preview: Python tests and archive checks are not full Blender/Windows/macOS installation or real GPU validation. ModelScope is not a guaranteed free or unlimited inference service. Check upstream licenses and quotas.

建议先备份 .blend 和偏好设置，再安装适合的 ZIP。魔搭需自行部署并验证云端 GPU；所有平台真实推理与 Blender 实机表现仍待验证。

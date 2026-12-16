# AI Keyframe Animator v4.4.0 — Unified Motion Studio

**4.4.0：精简与稳定性修复版。** 彻底移除「通用道具交互 · Universal Prop Studio」（道具规划、接触点、运球等全部道具模块、面板与操作符），插件聚焦人物动作：FlowHMR 视频动捕、HY-Motion 文字动作、动作库/重定向/无缝拼接、骨骼局部精修与简单动作。修复 AI 局部精修未打关键帧骨骼偏移逐帧叠加和欧拉角跨 ±180° 翻转；修复拼接/多人同场目标骨架缺少 hips 通道、AXIS_ANGLE 骨骼烘焙丢动画、损坏 `.hymotion.json` 中断流程和 SMART 接缝多 1 帧；程序化文字动作支持 `raises both arms` 等英文表达。新用户默认程序化 CPU 与文字动作免费锁定；八种文字动作后端全部保留。真实本地模型推理仍待验证。

**4.4.0: simplification and stability release.** Removes the Universal Prop Studio (prop planning, contact sockets, dribbling and all related modules/operators) and focuses on character motion: FlowHMR video mocap, HY-Motion text-to-motion, motion library/retargeting/stitching, and local skeletal refinement. Fixes unkeyed-bone offset accumulation and Euler wraparound in local refinement; missing hips channels, AXIS_ANGLE baking, corrupt `.hymotion.json` handling and the extra SMART seam frame in stitching/multi-actor retargeting; and English phrasing such as `raises both arms` in procedural text motion. New users still default to procedural CPU with the text-motion no-cloud-cost lock.

- Blender 4.2+ extension `ai_keyframe_animator-4.4.0-blender42plus.zip`; Blender 3.6–4.1 legacy archive remains experimental.
- Existing prop Actions and prop-related custom data in older `.blend` files are preserved as ordinary data but have no panel entry.
- No bundled model weights; no automatic cloud unlocking. ModelScope deployment remains optional and may incur fees.
- Validated with headless Blender 5.0 registration/panel checks and Python regression tests; no real model inference, Blender 4.2 runtime or end-to-end OS setup validation.

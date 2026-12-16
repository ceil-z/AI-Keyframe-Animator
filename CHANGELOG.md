# 4.4.0 Simplification and stability fixes

- Remove the Universal Prop Studio (rigid-prop interaction): all five `prop_*` modules, its side-panel, operators and `scene.ai_prop_studio` settings are gone.
- Fix AI/local skeletal refinement: unkeyed bones no longer accumulate offsets across frames; Euler values stay continuous across ±180°; smooth, arm-clearance and grounding repairs share the fix.
- Fix motion stitching and multi-actor retargeting: missing hips channels no longer raise `KeyError`; AXIS_ANGLE bones are baked with their rotation mode; invalid `.hymotion.json` files are skipped with a warning; SMART seam intervals no longer add one extra frame.
- Procedural text motion accepts common English plural phrasings such as `raises both arms`.

# 4.2.2 Unified Motion Studio Preview

- Preserve all eight text-motion backends and FlowHMR, motion/prop workflows, local runtimes and cross-platform installers.
- Allow loopback-only official HY-Motion and ComfyUI under text-motion fee lock; force direct English, skip director and block fallback.
- Recognize all eight setup profiles; never silently unlock remote access or grant trust to model code.
- Add regression tests for local locked routes and profile switching.

# 4.2.1 Free CPU Preview

- Local procedural CPU, MDM 50-step and DiP 10-step adapters; default text-motion fee lock.
- Offline worker, cancellation, timeout, source labels, direct prompts, 30fps conversion.
- Experimental: separate upstream weights/dependencies; true model inference and Blender runtime not verified.

# Changelog

## 4.2.0 — integration preview

- Merge 3.3.6 motion generation, smart stitching, editable recipes and recoverable library removal into 4.1.0 cross-platform distribution.
- Add ModelScope deploy archive and optional explicit quota fallback, separate credentials and backend URLs.
- Retain legacy and extension packaging, backend center, Windows/macOS installer and CI. Fix RNA property annotations and setup profile routing.
- Bilingual docs and existing-repository update instructions; no claims of completed GPU or Blender validation.

## 4.1.0 — cross-platform preview

- Windows quick setup, Blender version selection and separate legacy/extension archives.
- macOS quick setup and managed CPU/ComfyUI experimental configuration.
- Explicit Windows-only FlowHMR desktop launch; cross-platform FBX import/browser path.
- Legacy `bl_info`, corrected Blender RNA property annotations, retained Action compatibility layer.
- GitHub Release builder, SHA256 checksums, CI matrix and prerelease gating.
- Preserve previous motion/prop engines, including dribble; no new inference model.
- No real Windows/macOS/Blender/model test was run in the authoring environment.

### Documentation edition / 中英文文档修订

- Complete independent Chinese and English installation and user guides, including UI label mapping, defaults, examples and troubleshooting.
- English and Chinese GitHub README, bilingual Release notes, and bilingual maintainer publication guides.
- Both setup archives include both language manuals; separate Markdown manual assets are built with checksums.
- No animation engine changes; this is the pre-publication documentation edition of 4.1.0.

中文：完整中英文安装、功能说明及发布维护指南；动画引擎不变。已公开旧标签时请使用新版本重新发布。

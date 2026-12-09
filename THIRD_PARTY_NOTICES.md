# Third-party software and model notices

The Blender add-on retains its original `GPL-3.0-or-later` manifest declaration. Confirm your redistribution rights to the original code before making the repository public. The full GPL v3 text is in LICENSE. The repository does not include external executable programs, models, sample character meshes, videos, or credentials.

The setup scripts fetch optional components from their upstream projects after user consent. Their licenses are separate and not overridden by this project's GPL:
- [FlowHMR](https://github.com/flowhmr/flowhmr) — Apache-2.0 source; weights under their respective model cards. Cite Wang et al., FlowHMR: Physically Plausible Motion Capture from Video, arXiv:2610.03691.
- [FlowHMR-Windows](https://github.com/xiaoerofficial021-collab/FlowHMR-Windows) — Apache-2.0 project; consult upstream THIRD_PARTY_NOTICES.md.
- [HY-Motion 1.0](https://github.com/Tencent-Hunyuan/HY-Motion-1.0) — see the project's license and [model card](https://huggingface.co/tencent/HY-Motion-1.0). Cite arXiv:2512.23464.
- [ComfyUI](https://github.com/Comfy-Org/ComfyUI), [ComfyUI-HY-Motion1](https://github.com/jtydhr88/ComfyUI-HY-Motion1) — separate licenses and dependency notices.
- Qwen, CLIP, PyTorch and other downloaded dependencies: see their own repositories and model cards.
- SMPL-H/MANO: user must obtain from [official site](https://mano.is.tue.mpg.de/) and accept applicable terms; not bundled.
- DeepSeek/Hugging Face: user-provided service credentials, terms, quotas and costs apply.

This is an independent integration, not an official release of Tencent, Blender, FlowHMR or the other referenced projects.

ModelScope Studio / Notebook: user-authorized compute and access control; platform terms and upstream model licenses apply. No public service or model weights are bundled.

## Optional MDM / DiP CPU runtime

The adapter calls a separately installed upstream project, [MDM](https://github.com/GuyTevet/motion-diffusion-model), MIT, copyright Guy Tevet (2022); [DiP](https://github.com/GuyTevet/motion-diffusion-model/blob/main/DiP.md). No upstream source or weights are redistributed here. Users must separately review the terms of model checkpoints, HumanML3D, SMPL, CLIP/DistilBERT and dependencies before use and redistribution.

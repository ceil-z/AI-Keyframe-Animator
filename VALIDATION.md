# Validation status — 4.4.0 Simplification and Stability

Completed in this environment:
- Blender 5.0 headless register/unregister/re-register checks; all addon Python modules compile; the six remaining panels draw with a mock layout; no `prop_*` modules, `ai_prop.*` operators, `VIEW3D_PT_ai_prop_studio` panel or `ai_prop_studio` scene property remain.
- 8 headless regression tests for refinement and stitching: unkeyed bones keep constant angles during refinement (no accumulation), keyed refinement, smooth/arm-clearance/grounding repair, SMART/CROSSFADE/BRIDGE stitching, corrupt `.hymotion.json` skip, multi-actor retargeting with a corrupt JSON warning and AXIS_ANGLE bones.
- Python unit tests via `python -m unittest discover -s tests -p "test_*.py"`; release builder checks Python 3.10-compatible syntax, version consistency, credential patterns, ZIP CRC/member paths and SHA256.
- Not validated: Windows/macOS installation, GitHub Actions execution, Blender 4.2 runtime, real FlowHMR/HY-Motion/MDM/DiP inference, real user `.blend` projects or GUI interaction.

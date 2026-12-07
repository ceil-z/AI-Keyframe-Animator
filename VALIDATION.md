# Validation status

Current authoring environment: Python, no Blender, no Windows PowerShell, no macOS, no model/GPU execution.

Local checks passed: Python 3.10-compatible AST parsing of all Python sources, five regression tests (dribble, plan validation, mocked inference through the real localhost bridge and cache, URL policy, RNA annotation checks), and bash syntax checks for macOS setup/start/publish scripts. Windows PowerShell execution was not available. Release ZIP integrity and SHA256 checked during build. GitHub Actions is prepared, not yet executed remotely. It runs Python core tests on Linux/Windows/macOS, source-based Blender registration and Action smoke tests on a version matrix, then builds a prerelease on a matching tag. It is not a complete installer test or model-inference test.

No actual Windows/macOS installation, FlowHMR MCP model generation, HY-Motion CPU/CUDA/MPS/XPU/ROCm inference, or real animation bake with supplied assets has been performed here. Legacy and 5.x support remain targets, not certifications.

# Validation status — 4.2.2 Unified Motion Studio Preview

Completed in this environment:
- 19 Python regression tests passed, including four new backend-policy tests, procedural CPU templates, cached motion, simulated MDM/DiP worker, actual loopback HTTP bridge with a simulated inference engine, mocked ComfyUI route, explicit HF-quota fallback, all eight setup profiles and key isolation, locked director/remote request/fallback blocking, queue and library tests.
- macOS Setup.command and StartBackend.command shell syntax checks passed.
- Release builder verifies Python 3.10-compatible syntax, version consistency, common secret patterns, ZIP CRC and member paths, and SHA256 for release assets.
- Public GitHub main/README and Releases inspected; v4.2.0 (release commit 6d4bb17) is the published baseline. Source changes based on the local 4.2.1 bundle; no full remote clone or file-by-file remote diff.

Not validated: real MDM/DiP or HY-Motion/ComfyUI inference, real FlowHMR pipeline, GPU/RAM/speed, Blender runtime registration/retargeting, Windows PowerShell syntax execution, Windows/macOS installation, remote GitHub Actions or cloud deployment. The lock is scoped to text-to-motion requests; local services may contact external systems independently. ModelScope is optional and may incur fees. No paid resources were used for these tests.

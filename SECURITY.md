# Security policy / 安全说明

This is a preview release. Do not post API keys, video files, userpref.blend, setup.json, logs containing authorization headers, or proprietary character assets in public issues. Report vulnerabilities through the repository owner's private reporting channel when enabled. Rotate exposed API keys. Only run setup scripts from a trusted release after checking the SHA256SUMS file. No model weights or API credentials are included.

Local inference services default to loopback. Do not expose unauthenticated local inference or FlowHMR MCP ports publicly. The Windows scripts invoke PowerShell with a process-scoped execution-policy override; no global policy is changed. macOS scripts are unsigned shell launchers, not notarized applications. Do not disable OS security controls. Cloud video/LLM services may receive user-selected content.

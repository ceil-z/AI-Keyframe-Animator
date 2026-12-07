# 将项目发布到你自己的 GitHub

本源码包已准备好，但未上传任何 GitHub 账号。你需要在自己的电脑登录 GitHub。先确认你拥有源代码的再分发权利，尤其不要上传原始个人模型、视频、私密资料或 API Key。

## 方式一：首次发布辅助脚本

安装 Git：https://git-scm.com/downloads
安装 GitHub CLI：https://cli.github.com/
如果 Git 未设置提交者身份，先在终端执行 `git config --global user.name "你的名字"`、`git config --global user.email "你的 GitHub 提交邮箱"`（可用 GitHub noreply 邮箱）。

完整解压源码 ZIP，打开其 `AI-Keyframe-Animator` 目录。Windows 双击 `Publish-GitHub.cmd`；macOS 双击 `Publish-GitHub.command` 或运行 `bash ./Publish-GitHub.command`。按提示在浏览器认证 GitHub（脚本不索取 PAT），输入仓库名、可见性，确认 YES。默认 private，明确选择 public 才公开。脚本面向新仓库，已有 .git 时退出，不覆盖旧仓库。

脚本提交源码、创建仓库、推送 main 和 `v4.1.0` tag。GitHub Actions 全部测试通过才发布预览版 Release；若失败，去 Actions 查看失败日志修复。GitHub 组织可能需要额外工作流权限审批。

## 方式二：使用 GitHub CLI 手动发布

在源码根目录，先检查将上传的文件，然后：

```bash
gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git
git init -b main
git add .
git status --short
git commit -m "Initial cross-platform preview"
gh repo create AI-Keyframe-Animator --source=. --public --remote=origin --push
git tag v4.1.0
git push origin v4.1.0
```

需要私有仓库时用 `--private` 替换 `--public`。如果仓库已存在，不重新创建：先正确设置 remote（确认目标 URL），再提交/推送；不要 force push，不要覆盖已经发布的 tag。

## 手工 Release 备用

在 GitHub 仓库 Releases → Draft a new release，选择现有 `v4.1.0` tag，填写 RELEASE_NOTES.md，勾选 pre-release，上传预先生成的四个 ZIP、USER_GUIDE_zh.md、USER_GUIDE_en.md 和 SHA256SUMS.txt。如果 CI 失败，先判断失败原因；不要把失败或未经验证的构建标为稳定版。

自动构建只需 Python 3.11+：
`python scripts/build_release.py`。输出在 `dist/`，每次打包使用相同源码；脚本扫描常见密钥格式，但不能替代人工审查。源 ZIP 与 Release ZIP 不同：Release ZIP 给终端用户，源 ZIP 给维护者。

## 后续更新

更新 VERSION、manifest 和 legacy bl_info，并同步安装脚本、文件名及文档版本；运行测试和构建；提交后新建新版本 tag（不能重复使用旧 tag）。完整 CI 通过后发布。Windows/macOS 模型安装是联网引导，CI 不下载模型和授权权重，不证明实际模型推理成功。

本次为 4.1.0 中英文文档修订，适用于尚未发布 v4.1.0 的首次发布场景。如果此前已推送或发布同名 tag，请正常提交文档更新；需要重新打包 Release 时使用新版本，不要强制改写既有标签或静默替换已公开的校验值。

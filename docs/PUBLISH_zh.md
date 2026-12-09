# 更新 ceil-z/AI-Keyframe-Animator

适用于已有仓库。源码包基于 4.2.1 本地源码，公开仓库页面已核实为 main / v4.2.0（6d4bb17）；未直接克隆远端逐文件核对。先确认远端仍适合 4.2.2，若标签已存在或版本更高，调整 VERSION、manifest、bl_info、脚本及文档，重新构建，勿覆盖旧 tag。需要仓库写权限；没有权限则 fork 后提 PR。不要在已有仓库执行首次发布脚本。

## 推荐：先建立分支，再合并 PR

1. 安装 Git 和 Python 3.11+。解压本包，记下其中 `AI-Keyframe-Animator` 源码目录的绝对路径。登录 GitHub 或使用 GitHub Desktop/CLI 完成自己的认证。
2. 在源码目录外新建工作区，执行（如果默认分支不是 main，使用实际分支）：

```bash
git clone https://github.com/ceil-z/AI-Keyframe-Animator.git
cd AI-Keyframe-Animator
git fetch --tags
git tag --list v4.2.2
git switch -c release/v4.2.2
```

3. 以下命令中的路径指向解压的源码目录（不是刚 clone 的目录）。先预览，确认后加 --apply。脚本不删除仓库额外文件、不提交、不推送；如果远端已有更晚修改，必须审查冲突，不要盲目覆盖。

```bash
python "<解压源码目录>/scripts/stage_existing_update.py" .
python "<解压源码目录>/scripts/stage_existing_update.py" . --apply
git status --short
git diff --stat
git diff
python -m pip install numpy scipy
python -m unittest discover -s tests
python scripts/build_release.py
```

4. 审核源代码与许可证，确认无 API Key 或私人文件。提交审核分支：

```bash
git add .
git diff --cached --stat
git commit -m "Release 4.2.2 preview: Unified Motion Studio"
git push -u origin release/v4.2.2
```

5. 打开 https://github.com/ceil-z/AI-Keyframe-Animator/pulls 创建 PR（base 为实际默认分支，compare 为 release/v4.2.2）。检查 Actions，确认后合并。
6. 更新到合并后的 main，再建立并推送版本标签（若已存在，停止）：

```bash
git switch main
git pull --ff-only
git tag -a v4.2.2 -m "AI Keyframe Animator 4.2.2 preview"
git push origin v4.2.2
```

GitHub Actions 全部通过才创建 Preview Release；检查 Actions 和 Releases。不会重写历史，不需要将 GitHub PAT 写进代码。旧 Publish-GitHub.cmd/.command 仅用于首次创建新仓库。

## 手动发布备用

若不使用自动 Release，先上传/合并源码并验证。打开 https://github.com/ceil-z/AI-Keyframe-Animator/releases/new ，选择 `v4.2.2`（确保指向已合并的正确 commit），标题 `AI Keyframe Animator v4.2.2 (Preview)`，粘贴 RELEASE_NOTES.md，勾选 pre-release。上传外层发布包中 Release-Assets 下的五个 ZIP、两份完整手册、两份 CPU 指南和 SHA256SUMS.txt。若自动工作流也会发布，避免同时操作；CI 失败先检查原因。不要上传外层 ZIP 当成 Blender 安装包。

## 维护

以后每次更新使用新版本 tag，检查 GitHub Actions、Blender 实机及后端模型。模型权重、密钥、用户素材不要进入仓库。当前为预览版；自动构建不等于真实模型推理成功。

#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[ -f VERSION ] && [ -f .github/workflows/release.yml ]
[ ! -e .git ] || { echo "Existing Git repo; use docs/PUBLISH_zh.md";exit 1; }
command -v git >/dev/null && command -v gh >/dev/null || { echo "Install git and GitHub CLI first";exit 1; }
gh auth status || gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git
owner="$(gh api user --jq .login)"
read -r -p "Repository name under $owner (default AI-Keyframe-Animator): " name
name="${name:-AI-Keyframe-Animator}"
[[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$ ]]
read -r -p "Visibility (public/private; default private): " visibility
visibility="${visibility:-private}"
[[ "$visibility" == public || "$visibility" == private ]]
echo "Target: https://github.com/$owner/$name"
read -r -p "Confirm redistribution rights/no private assets and create repository? Type YES: " confirm
[ "$confirm" = YES ] || exit 0
git init -b main
git add .
git status --short
git commit -m "Initial cross-platform preview"
gh repo create "$owner/$name" --source=. "--$visibility" --remote=origin --push
tag="v$(tr -d '\r\n' < VERSION)"
git tag "$tag"
git push origin "$tag"
echo "Repository and tag submitted; Release depends on CI."
echo "https://github.com/$owner/$name/actions"

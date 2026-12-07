# Publishing AI Keyframe Animator to your GitHub account

This repository is prepared for publication; it has not been uploaded to a GitHub account. Authenticate locally on your own computer. Confirm that you have redistribution rights to the source and that no private models, videos, credentials or personal material will be uploaded.

## 1. First-publication helper

Install [Git](https://git-scm.com/downloads) and [GitHub CLI](https://cli.github.com/). If your Git identity is not configured, set it locally, for example:

```bash
git config --global user.name "Your name"
git config --global user.email "Your GitHub commit email"
```

A GitHub noreply address is an option. Extract the entire maintainer ZIP and enter `AI-Keyframe-Animator`. On Windows run `Publish-GitHub.cmd`; on macOS run `Publish-GitHub.command` or `bash ./Publish-GitHub.command`. Authenticate through your own browser. The helper does not ask you to paste a personal access token. Choose the repository name and visibility, then type `YES` to confirm. The default is private; select public explicitly if you intend to publish publicly.

The helper is for a new repository only. It exits if `.git` already exists. It commits source, creates the repository, pushes `main` and pushes `v4.1.0`. GitHub Actions publishes the preview only if its configured tests pass. Check Actions for failures and any organization-level approvals.

## 2. Manual publication using GitHub CLI

Inspect the extracted source first. From its root, run:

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

Use `--private` instead of `--public` when appropriate. For an existing repository, configure the intended remote, commit the changes and push normally; do not force-push or overwrite a released tag.

## 3. Manual Release alternative

In GitHub, open Releases → Draft a new release. Choose the existing `v4.1.0` tag, use `RELEASE_NOTES.md` (bilingual), mark it as a pre-release, and attach the four ZIPs, `USER_GUIDE_zh.md`, `USER_GUIDE_en.md` and `SHA256SUMS.txt` from Release-Assets. If CI failed, understand and fix the failure first. Do not describe an unverified package as stable.

To build release assets locally with Python 3.11+:

```bash
python scripts/build_release.py
```

Assets are written to `dist/`. Common key patterns are scanned, but the scan does not replace human review. Source archives are for maintainers; Setup archives are for end users. Both OS-specific Setup archives contain the two complete language manuals and language-specific README files.

## 4. Later updates

Update VERSION, the extension manifest, legacy `bl_info`, filenames, setup references and documentation consistently. Test, build, commit and push a new version tag. Do not reuse published tags. This 4.1.0 bilingual documentation edition is intended for the first v4.1.0 publication; if that tag has already been published, commit the docs separately and use a new version for a rebuilt Release rather than silently replacing existing assets/checksums.

The Windows/macOS installers remain online bootstrap scripts. CI does not fetch licensed model weights or run full model inference, and passing CI does not prove real GPU compatibility.

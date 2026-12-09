# Update ceil-z/AI-Keyframe-Animator

This source tree builds on the local 4.2.1 bundle. The public GitHub page was checked (main, latest published v4.2.0, release commit 6d4bb17); no full remote clone/diff was performed. Confirm 4.2.2 is unused and newer than the remote release; otherwise increment all version fields and rebuild. Do not rewrite tags or force-push. You need write access or a fork/PR.

Clone outside the extracted source folder. Create a review branch:

```bash
git clone https://github.com/ceil-z/AI-Keyframe-Animator.git
cd AI-Keyframe-Animator
git fetch --tags
git tag --list v4.2.2
git switch -c release/v4.2.2
python "<extracted-source>/scripts/stage_existing_update.py" .
python "<extracted-source>/scripts/stage_existing_update.py" . --apply
git status --short
git diff
python -m pip install numpy scipy
python -m unittest discover -s tests
python scripts/build_release.py
```

The helper copies changed files only, never deletes unrelated files, commits or pushes. Review possible newer remote changes and redistribution rights before committing.

```bash
git add .
git diff --cached --stat
git commit -m "Release 4.2.2 preview: Unified Motion Studio"
git push -u origin release/v4.2.2
```

Open a PR against the actual default branch, review CI and merge. Then (substitute actual default branch if not main):

```bash
git switch main
git pull --ff-only
git tag -a v4.2.2 -m "AI Keyframe Animator 4.2.2 preview"
git push origin v4.2.2
```

The workflow publishes a prerelease only if tests pass. Existing `Publish-GitHub.*` scripts are for new repositories, not updates. For a manual prerelease, select the tag pointing to the merged commit in Releases, use RELEASE_NOTES.md, attach all five ZIPs, the two guides and SHA256SUMS.txt. Do not race the automated workflow. Never include secrets, personal assets, or weights. See the Chinese guide for detailed instructions.

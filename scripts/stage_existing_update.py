"""Stage a reviewed update in an existing clean clone; does not commit or push."""
import argparse, shutil, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
TARGET="ceil-z/AI-Keyframe-Animator"
def git(path,*args):
    return subprocess.check_output(["git","-C",str(path),*args],text=True).strip()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("clone",type=Path);p.add_argument("--apply",action="store_true")
    a=p.parse_args();dst=a.clone.resolve()
    if dst==ROOT or ROOT in dst.parents or dst in ROOT.parents:raise SystemExit("Use a separate clone directory")
    if Path(git(dst,"rev-parse","--show-toplevel")).resolve()!=dst:raise SystemExit("Not repository root")
    remote=git(dst,"remote","get-url","origin").rstrip("/").removesuffix(".git")
    if remote not in ("https://github.com/"+TARGET,"git@github.com:"+TARGET,"ssh://git@github.com/"+TARGET):raise SystemExit("Unexpected origin: "+remote)
    if git(dst,"status","--porcelain"):raise SystemExit("Commit or stash changes first; clone must be clean")
    if git(dst,"branch","--show-current") in ("main","master",""):raise SystemExit("Create a review branch first (git switch -c release/v4.2.0)")
    tag="v"+(ROOT/"VERSION").read_text().strip()
    if git(dst,"tag","--list",tag):raise SystemExit("Version tag already exists locally; choose a new version before applying")
    files=[]
    for f in sorted(ROOT.rglob("*")):
        rel=f.relative_to(ROOT)
        if not f.is_file() or any(x in {".git","dist","__pycache__",".pytest_cache"} for x in rel.parts) or f.suffix==".pyc":continue
        target=dst/rel
        if target.is_symlink() or any(x.is_symlink() for x in target.parents if x!=dst and dst in x.parents):raise SystemExit("Refusing symlink: "+str(rel))
        if target.exists() and not target.is_file():raise SystemExit("Path conflict: "+str(rel))
        if not target.exists() or target.read_bytes()!=f.read_bytes():files.append((f,rel))
    for f,rel in files:
        print(rel)
        if a.apply:
            target=dst/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(f,target)
    print(f"{len(files)} changed files; {'copied, review git diff before committing' if a.apply else 'dry run; add --apply to copy'}; no commits or pushes made.")
if __name__=="__main__":main()

"""Build deterministic source-derived Release assets. Python 3.11+, stdlib only."""
from pathlib import Path
import ast, hashlib, io, re, stat, sys, tomllib, zipfile

ROOT=Path(__file__).resolve().parents[1]
VERSION=(ROOT/"VERSION").read_text().strip()
DIST=ROOT/"dist"
ADDON=ROOT/"addon"/"ai_keyframe_animator"
EXT=f"ai_keyframe_animator-{VERSION}-blender42plus.zip"
LEG=f"ai_keyframe_animator-{VERSION}-legacy36_41.zip"
SECRET=re.compile(rb"\bhf_[A-Za-z0-9]{25,}\b|\bsk-[0-9a-fA-F]{25,}\b|\bgh[pousr]_[A-Za-z0-9]{25,}\b|\bgithub_pat_[A-Za-z0-9_]{25,}\b")
def check(path,data):
    if SECRET.search(data):raise ValueError(f"Possible credential in {path}")
    if str(path).endswith(".py"):ast.parse(data.decode("utf-8"),filename=str(path),feature_version=(3,10))
def add(z,name,data,mode=0o644):
    info=zipfile.ZipInfo(name,(2026,1,1,0,0,0))
    info.create_system=3
    info.external_attr=(stat.S_IFREG|mode)<<16
    info.compress_type=zipfile.ZIP_DEFLATED
    z.writestr(info,data,compresslevel=9)
def put(z,path,name=None):
    data=path.read_bytes()
    if path.suffix not in (".zip",".gz"):check(path,data)
    add(z,name or path.name,data,0o755 if path.suffix in (".command",".sh") else 0o644)
def walk(folder):
    return sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix!=".pyc")
def build():
    DIST.mkdir(exist_ok=True)
    m=tomllib.loads((ADDON/"blender_manifest.toml").read_text())
    assert m["version"]==VERSION and m["blender_version_min"]=="4.2.0"
    for out,legacy in ((EXT,False),(LEG,True)):
        prefix="ai_keyframe_animator/" if legacy else ""
        with zipfile.ZipFile(DIST/out,"w") as z:
            for p in walk(ADDON):
                if legacy and p.name=="blender_manifest.toml":continue
                put(z,p,prefix+p.relative_to(ADDON).as_posix())
            put(z,ROOT/"docs"/"FREE_CPU_zh.md",prefix+"FREE_CPU_zh.md")
            put(z,ROOT/"docs"/"FREE_CPU_en.md",prefix+"FREE_CPU_en.md")
            put(z,ROOT/"LICENSE",prefix+"LICENSE")
            put(z,ROOT/"THIRD_PARTY_NOTICES.md",prefix+"THIRD_PARTY_NOTICES.md")
    release_files=[DIST/EXT,DIST/LEG]
    for platform,folder in (("Windows","windows"),("macOS","macos")):
        out=DIST/f"AI_Keyframe_Animator-{VERSION}-{platform}-Setup.zip"
        with zipfile.ZipFile(out,"w") as z:
            for p in walk(ROOT/"setup"/folder):put(z,p,p.relative_to(ROOT/"setup"/folder).as_posix())
            for p in walk(ROOT/"runtime"):put(z,p,"runtime/"+p.relative_to(ROOT/"runtime").as_posix())
            for name in (EXT,LEG):put(z,DIST/name)
            for name in ("README.md","README_zh.md"):
                body=(ROOT/name).read_text(encoding="utf-8")
                body=body.replace("(docs/USER_GUIDE_zh.md)","(USER_GUIDE_zh.md)").replace("(docs/USER_GUIDE_en.md)","(USER_GUIDE_en.md)")
                body=body.replace("(docs/PUBLISH_zh.md)","(PUBLISH_zh.md)").replace("(docs/PUBLISH_en.md)","(PUBLISH_en.md)")
                body=body.replace("(docs/FREE_CPU_zh.md)","(FREE_CPU_zh.md)").replace("(docs/FREE_CPU_en.md)","(FREE_CPU_en.md)")
                data=body.encode("utf-8");check(name,data);add(z,name,data)
            for name in ("LICENSE","THIRD_PARTY_NOTICES.md","CHANGELOG.md","VALIDATION.md","RELEASE_NOTES.md","SECURITY.md"):
                put(z,ROOT/name)
            for name in ("USER_GUIDE_zh.md","USER_GUIDE_en.md","PUBLISH_zh.md","PUBLISH_en.md","FREE_CPU_zh.md","FREE_CPU_en.md"):
                put(z,ROOT/"docs"/name,name)
        release_files.append(out)
    studio=DIST/f"AI_Motion_Studio-{VERSION}-ModelScope-Deploy.zip"
    with zipfile.ZipFile(studio,"w") as z:
        for p in walk(ROOT/"deploy"/"modelscope"):
            put(z,p,p.relative_to(ROOT/"deploy"/"modelscope").as_posix())
    release_files.append(studio)
    for p in release_files:
        with zipfile.ZipFile(p) as z:
            assert z.testzip() is None
            assert all(not n.startswith("/") and ".." not in Path(n).parts for n in z.namelist())
            for n in z.namelist():
                if n.endswith((".py",".toml",".ps1",".cmd",".md",".command")):check(n,z.read(n))
        print(p.name,p.stat().st_size)
    for name in ("USER_GUIDE_zh.md","USER_GUIDE_en.md","FREE_CPU_zh.md","FREE_CPU_en.md"):
        data=(ROOT/"docs"/name).read_bytes()
        check(name,data)
        (DIST/name).write_bytes(data)
        release_files.append(DIST/name)
    (DIST/"SHA256SUMS.txt").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(release_files)),encoding="ascii",newline="\n")
    return release_files
if __name__=="__main__":build()

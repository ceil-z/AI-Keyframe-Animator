"""Download an official Blender archive for CI, then run a headless smoke test."""
import hashlib, os, platform, re, subprocess, sys, tempfile, urllib.request, tarfile, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def download(url,target):
    with urllib.request.urlopen(url,timeout=120) as response,target.open("wb") as out:
        while True:
            b=response.read(1024*1024)
            if not b:break
            out.write(b)
def run(version):
    if not re.fullmatch(r"\d+\.\d+\.\d+",version):raise ValueError(version)
    host=platform.system();arch=platform.machine().lower()
    suffix={"Linux":"linux-x64.tar.xz","Windows":"windows-x64.zip","Darwin":"macos-"+("arm64" if arch=="arm64" else "x64")+".dmg"}[host]
    name=f"blender-{version}-{suffix}"
    url=f"https://download.blender.org/release/Blender{'.'.join(version.split('.')[:2])}/"
    with tempfile.TemporaryDirectory(prefix="blender-ci-") as td:
        d=Path(td);archive=d/name
        sums=urllib.request.urlopen(url+f"blender-{version}.sha256",timeout=30).read().decode()
        match=[line.split()[0] for line in sums.splitlines() if line.strip().endswith(name)]
        if len(match)!=1 or not re.fullmatch(r"[a-fA-F0-9]{64}",match[0]):raise RuntimeError("Missing checksum for "+name)
        download(url+name,archive)
        with archive.open("rb") as r:actual=hashlib.file_digest(r,"sha256").hexdigest()
        if actual!=match[0].lower():raise RuntimeError("Blender checksum mismatch")
        mount=None
        try:
            if host=="Linux":
                with tarfile.open(archive) as t:t.extractall(d,filter="data")
                b=next(p for p in d.glob("*/blender") if p.is_file())
            elif host=="Windows":
                with zipfile.ZipFile(archive) as z:z.extractall(d)
                b=next(d.glob("*/blender.exe"))
            else:
                mount=d/"mounted";mount.mkdir()
                subprocess.run(["hdiutil","attach",str(archive),"-readonly","-nobrowse","-mountpoint",str(mount)],check=True)
                b=mount/"Blender.app"/"Contents"/"MacOS"/"Blender"
            subprocess.run([str(b),"--background","--factory-startup","--python-exit-code","1","--python",str(ROOT/"tests"/"blender_smoke.py")],check=True)
        finally:
            if mount and (mount/"Blender.app").exists():subprocess.run(["hdiutil","detach",str(mount)],check=False)
if __name__=="__main__":run(sys.argv[1])

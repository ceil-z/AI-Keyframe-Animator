"""Remove optional FBX/CUDA-specific entries; preserve other upstream requirements."""
import sys,re
from pathlib import Path
src,dest,mode=sys.argv[1:]
lines=[]
for line in Path(src).read_text(encoding="utf-8").splitlines():
    clean=line.strip().lower()
    if clean.startswith(("--extra-index-url","--index-url","fbxsdkpy","bitsandbytes")):continue
    if mode=="official" and re.match(r"^(torch|torchvision)(?:[<=>!~;\s]|$)",clean):continue
    lines.append(line)
Path(dest).write_text("\n".join(lines)+"\n",encoding="utf-8")

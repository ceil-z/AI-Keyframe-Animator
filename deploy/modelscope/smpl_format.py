"""Convert upstream SMPL-H axis-angle arrays to the plugin's cache format."""
import math

def motion_document(smpl):
    def rows(v):
        if hasattr(v,"detach"):v=v.detach().cpu()
        return v.tolist() if hasattr(v,"tolist") else list(v)
    rh=rows(smpl["Rh"]); tr=rows(smpl["trans"]); po=rows(smpl["poses"])
    if not (len(rh)==len(tr)==len(po) and 2<=len(po)<=3600):
        raise ValueError("Invalid SMPL-H frame counts")
    frames=[]
    for a,b,c in zip(rh,tr,po):
        if not (len(a)==3 and len(b)==3 and len(c)==156):raise ValueError("Expected 52-joint axis-angle poses")
        a,b,c=[[float(x) for x in q] for q in (a,b,c)]
        if not all(math.isfinite(x) for q in (a,b,c) for x in q):raise ValueError("Nonfinite motion")
        frames.append({"Rh":a,"Th":b,"poses":c})
    return {"format":"hymotion_smplh_v1","fps":30.0,"frames":frames}

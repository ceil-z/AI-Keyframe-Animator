"""Semantic classification and geometry evidence; no bpy dependency."""
import numpy as np

SOCKETS=("AUTO","GRIP_R","GRIP_L","USE","BASE","CENTER","CUSTOM_A","CUSTOM_B")
BODY_STATES=("BODY","HEAD","CHEST","BACK","EAR","TARGET_A","TARGET_B","BOTH_HANDS")
PROFILE_ITEMS=[
    ("SWORD","剑 / 刀","通过护手和长轴估计抓握点"),
    ("HARMONICA","口琴 / 横向吹奏物","两侧握点、吹口"),
    ("TOOL","长柄工具","估计端部握点；须核对"),
    ("VESSEL","杯 / 瓶 / 容器","侧面握点、上部使用点"),
    ("PHONE","手机 / 平板 / 书","边缘握点、使用面"),
    ("BALL","球 / 圆形物","中心及两侧接触点"),
    ("GENERIC","任意刚性道具","通用接触点及自定义锚点")]
PROFILES={x[0] for x in PROFILE_ITEMS}
SIZE={"SWORD":.60,"HARMONICA":.075,"TOOL":.30,"VESSEL":.13,"PHONE":.10,"BALL":.14,"GENERIC":.15}

def semantic_kind(text):
    text=text.lower()
    groups=[
        ("SWORD",("剑","刀","sword","dagger","katana","saber")),
        ("HARMONICA",("口琴","harmonica")),
        ("VESSEL",("杯","瓶","罐","壶","碗","cup","bottle","mug","glass","kettle")),
        ("PHONE",("手机","电话","平板","书","相机","phone","tablet","book","camera")),
        ("BALL",("球","ball")),
        ("TOOL",("锤","斧","棒","杆","笔","勺","刷","枪","麦克风","伞","拐杖","hammer","axe","stick","brush","pen","microphone","umbrella"))]
    for kind,terms in groups:
        if any(t in text for t in terms):return kind
    return "GENERIC"

def sword_evidence(points,scale):
    from .prop_geometry import estimate
    B,c,gr,gl,use,L=estimate(points,scale,"SWORD",(0,0,1))
    q=(np.asarray(points,dtype=float)*np.asarray(scale,dtype=float))@B
    lo=q[:,0].min()
    profiles=[]
    for i in range(20):
        part=q[(q[:,0]>=lo+i*L/20)&(q[:,0]<=lo+(i+1)*L/20)]
        profiles.append(float(np.ptp(np.quantile(part[:,2],[.02,.98]))/L) if len(part)>10 else 0.)
    p=np.asarray(profiles)
    j=int(p.argmax());guard=float(p[j])
    before=p[1:max(2,j-1)]
    after=p[min(19,j+2):min(19,j+9)]
    handle=float(np.median(before)) if len(before) else 0.
    blade=float(np.median(after)) if len(after) else 0.
    # Guard must be off-center, flanked by narrower geometry, with enough sampled grip length.
    ratio=guard/max(handle,blade,1e-6)
    fraction=float((gr[0]-lo)/L)
    ok=(2<=j<=8 and guard>=.09 and .008<=handle<=.12 and blade>=.01
        and ratio>=1.65 and guard>=handle*2.1 and .025<=fraction<(j+.5)/20)
    return {"ok":bool(ok),"guard_fraction":round((j+.5)/20,4),
            "grip_fraction":round(fraction,4),"guard_width_ratio":round(guard,4),
            "handle_width_ratio":round(handle,4),"blade_width_ratio":round(blade,4),
            "contrast":round(ratio,3),"length":float(L)}

def profile_points(B,mid,gr,gl,use,lo,hi,kind,placeholder=False):
    """Positions in the PCA frame. Grip defaults are suggestions, not semantic guarantees."""
    mid=np.asarray(mid).copy();gr=np.asarray(gr).copy();gl=np.asarray(gl).copy();use=np.asarray(use).copy()
    L=hi[0]-lo[0]
    if placeholder:
        # A surrogate mesh has no meaningful sword blade/guard, bottle cap, etc.
        gr=mid.copy();gl=mid.copy();use=mid.copy()
        gr[0]+=.28*L;gl[0]-=.28*L;use[1]=lo[1]
    elif kind=="TOOL":
        gr=mid.copy();gr[0]=lo[0]+.18*L;gl=gr.copy();use=mid.copy();use[0]=hi[0]
    elif kind=="VESSEL":
        # Cylinder-like objects often have arbitrary PCA sign. Use top/bottom from imported up.
        # The caller supplies a gravity-aligned basis for vessels.
        gr=mid.copy();gr[0]=hi[0];gl=mid.copy();gl[0]=lo[0];use=mid.copy();use[2]=hi[2]
    elif kind=="PHONE":
        gr=mid.copy();gl=mid.copy();gr[0]+=.28*L;gl[0]-=.28*L;use=mid.copy();use[1]=lo[1]
    elif kind in ("BALL","GENERIC"):
        gr=mid.copy();gl=mid.copy();gr[0]+=.28*L;gl[0]-=.28*L;use=mid.copy();use[1]=lo[1]
    base=mid.copy();base[2]=lo[2]
    return {"CENTER":mid,"GRIP_R":gr,"GRIP_L":gl,"USE":use,"BASE":base,
            "CUSTOM_A":mid.copy(),"CUSTOM_B":mid.copy()}

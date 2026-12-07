"""Pure-Python event planner for rigid props; no Blender or API dependency."""
import math

STATES = {"RIGHT_HAND","LEFT_HAND","MOUTH","POCKET","HOVER","FLIGHT","WORLD",
          "BODY","HEAD","CHEST","BACK","EAR","TARGET_A","TARGET_B","BOTH_HANDS"}
SOCKETS = {"AUTO","GRIP_R","GRIP_L","USE","BASE","CENTER","CUSTOM_A","CUSTOM_B"}
DEFAULTS = {"distance": .22, "height": .10, "side": 0., "turns": 1.,
            "gain": 1., "arc": .18, "spin_axis": "X"}

def clamp(v,a,b): return max(a,min(b,v))
def smooth(t):
    t=clamp(t,0.,1.)
    return t*t*t*(10+t*(-15+6*t))
def finite(v, label):
    if isinstance(v,bool): raise ValueError(label+" 必须为数字")
    x=float(v)
    if not math.isfinite(x): raise ValueError(label+" 不是有限数字")
    return x
def validate(raw, start, end, hand):
    if isinstance(raw,dict) and "dribble" in raw:
        from .prop_dribble import validate_dribble
        result=validate_dribble(raw["dribble"],start,end)
        return {"summary":str(raw.get("summary",""))[:500],"phases":[{"frame":start,"state":"DRIBBLE","blend":0}],"dribble":result}
    if not isinstance(raw,dict) or not isinstance(raw.get("phases"),list):
        raise ValueError("计划必须包含 phases 数组")
    if hand not in ("RIGHT_HAND","LEFT_HAND"): raise ValueError("未知主手")
    out=[]; prev=start-1
    if not 1<=len(raw["phases"])<=64: raise ValueError("阶段数应为 1–64")
    for i, p in enumerate(raw["phases"]):
        if not isinstance(p,dict): raise ValueError("阶段必须为对象")
        f=finite(p.get("frame"),"frame")
        if f!=int(f) or not start<=f<=end or f<=prev:
            raise ValueError("阶段帧必须为范围内严格递增的整数")
        f=int(f)
        state=str(p.get("state","")).upper()
        if state=="HAND": state=hand
        if state not in STATES: raise ValueError("未知状态: "+state)
        if i==0 and f!=start: raise ValueError("首阶段必须从起始帧开始")
        if i==0 and state=="FLIGHT": raise ValueError("飞行前必须有释放状态")
        blend=int(clamp(finite(p.get("blend",6),"blend"),0,max(0,f-prev-1))) if i else 0
        q={"frame":f,"state":state,"blend":blend}
        for key,lo,hi in [("distance",-1,2),("height",-1,2),("side",-2,2),
                          ("turns",-20,20),("gain",0,4),("arc",0,2)]:
            q[key]=clamp(finite(p.get(key,DEFAULTS[key]),key),lo,hi)
        q["spin_axis"]=str(p.get("spin_axis","X")).upper()
        if q["spin_axis"] not in ("X","Y","Z"): raise ValueError("spin_axis 必须为 X/Y/Z")
        q["socket"]=str(p.get("socket","AUTO")).upper()
        if q["socket"] not in SOCKETS:raise ValueError("未知道具接触点: "+q["socket"])
        for key,lim in (("offset",3.),("rotation_deg",1440.)):
            v=p.get(key,[0,0,0])
            if not isinstance(v,(list,tuple)) or len(v)!=3:raise ValueError(key+" 必须是三元素数组")
            q[key]=[clamp(finite(k,key),-lim,lim) for k in v]
        freeze=p.get("freeze",False)
        if not isinstance(freeze,bool):raise ValueError("freeze 必须是布尔值")
        q["freeze"]=freeze
        if freeze and state in ("RIGHT_HAND","LEFT_HAND","HOVER","FLIGHT","WORLD","BOTH_HANDS"):
            raise ValueError("freeze 仅适用于身体或场景目标；静止世界空间请用 WORLD")
        if state=="WORLD" and q["socket"]!="AUTO":
            raise ValueError("WORLD 保持原始世界位姿，不接受 socket")
        if state=="BOTH_HANDS" and (q["socket"]!="AUTO" or any(q["offset"]) or any(q["rotation_deg"]) or freeze):
            raise ValueError("双手状态使用 GRIP_R / GRIP_L；不接受额外偏移、旋转或冻结")
        if state=="FLIGHT":
            if q["socket"]!="AUTO" or any(q["offset"]) or any(q["rotation_deg"]) or freeze:
                raise ValueError("FLIGHT 的位姿由释放和接收端点决定；请设置相邻阶段的接触点与偏移")
            # Full turns preserve the exact receiving orientation.
            q["turns"]=float(round(q["turns"]))
            q["blend"]=0
            if i and out[-1]["state"]=="FLIGHT": raise ValueError("不能连续使用 FLIGHT")
        if i and out[-1]["state"]=="FLIGHT": q["blend"]=0
        out.append(q);prev=f
    if out[-1]["state"]=="FLIGHT": raise ValueError("FLIGHT 必须有下一阶段作为接收终点")
    return {"summary":str(raw.get("summary",""))[:500],"phases":out}

def average(values,r=2):
    return [sum(values[max(0,i-r):i+r+1])/len(values[max(0,i-r):i+r+1]) for i in range(len(values))]

def local_plan(samples,start,end,hand,mode,prompt,blend=6,turns=1.,distance=.22,height=.10):
    """samples are normalized actual hand distances. Frames are absolute."""
    n=end-start+1
    if len(samples)!=n or n<2: raise ValueError("至少需要两帧完整动作")
    text=prompt.lower()
    wants_stow=any(t in text for t in ("放回","塞回","收回口袋","put back","return to pocket"))
    if mode=="AUTO":
        if any(t in text for t in ("口琴","嘴","吹奏","harmonica","mouth","drink")): mode="HARMONICA"
        elif any(t in text for t in ("抛","扔","接住","throw","toss","catch")): mode="THROW"
        elif any(t in text for t in ("凌空","悬浮","御剑","飞行","隔空","levitat","hover","telekinesis","fly")): mode="HOVER"
        elif any(t in text for t in ("口袋","掏出","pocket","draw from")): mode="DRAW"
        else: mode="HOLD"
    ph=[]; notes=[]
    def add(i,s,**kw):
        f=start+int(clamp(i,0,n-1))
        if ph and f<=ph[-1]["frame"]: return
        ph.append(dict(frame=f,state=s,blend=blend,**kw))
    pocket=average([x[hand]["pocket"] for x in samples])
    mouth=average([x[hand]["mouth"] for x in samples])
    if mode in ("HARMONICA","DRAW"):
        if mode=="HARMONICA" and n>=5:
            # Search real mouth approach; nearest frame then contiguous close interval.
            low=min(range(2,n),key=lambda i:mouth[i])
            threshold=max(.075,mouth[low]+.025)
            a=b=low
            while a>2 and mouth[a-1]<=threshold: a-=1
            while b<n-1 and mouth[b+1]<=threshold: b+=1
            if mouth[low]>.12: notes.append("手未明显靠近嘴部：需要检查接触或启用手腕修正")
            pickup=min(range(0,a),key=lambda i:pocket[i])
            if pickup>0: add(0,"POCKET")
            else: notes.append("动作开头已最接近口袋，直接从手持开始")
            add(pickup,hand)
            add(a,"MOUTH")
            if b<n-2:
                add(b+1,hand)
                if wants_stow and b+2<n:
                    put=min(range(b+2,n),key=lambda i:pocket[i])
                    add(put,"POCKET")
                    if pocket[put]>.13: notes.append("放回时手离口袋较远")
            if pocket[pickup]>.13: notes.append("未检测到明显口袋抓取：请核对抓取帧")
        else:
            pickup=min(range(0,max(1,int(n*.7))),key=lambda i:pocket[i])
            if pickup: add(0,"POCKET")
            add(pickup,hand)
            if pocket[pickup]>.13: notes.append("抓取帧为最近估计，手与口袋距离偏大")
    elif mode=="HOVER":
        add(0,"HOVER",turns=turns,distance=distance,height=height)
    elif mode=="THROW":
        add(0,hand)
        if n>=4:
            # Prefer an actual fast hand motion in first 65% of clip.
            vmax=max(range(1,max(2,int(n*.65))),key=lambda i:samples[i][hand]["speed"])
            rel=int(clamp(vmax,1,n-2))
            # Catch at a subsequent low-speed point, not necessarily last frame.
            lo=min(n-1,rel+max(1,int(n*.18)))
            catch=min(range(lo,n),key=lambda i:samples[i][hand]["speed"])
            add(rel,"FLIGHT",turns=turns,arc=max(.12,height))
            add(catch,hand)
            notes.append("抛接帧根据手速估算，请核对释放和接住时刻")
    else: add(0,hand)
    if not ph: add(0,hand)
    return validate({"summary":mode+"；"+("；".join(notes) or "基于当前姿态轨迹生成"),"phases":ph},start,end,hand)

def phase_indices(phases,f):
    """Return active and upcoming phase + weight, transitions end at contact frame."""
    i=0
    while i+1<len(phases) and phases[i+1]["frame"]<=f: i+=1
    if i+1<len(phases):
        nxt=phases[i+1]; width=nxt["blend"]
        if width and f>nxt["frame"]-width:
            return i,i+1,smooth((f-(nxt["frame"]-width))/width)
    return i,None,0.


def universal_plan(samples,start,end,hand,mode,prompt,blend=6,turns=1.,distance=.22,height=.10,targets=()):
    text=prompt.lower(); n=end-start+1
    if len(samples)!=n or n<2:raise ValueError("至少需要两帧完整动作")
    if mode=="AUTO":
        if any(k in text for k in ("双手","两手","both hands","two hands")):mode="TWO_HAND"
        elif any(k in text for k in ("换手","交给左手","交给右手","transfer","hand over")):mode="TRANSFER"
        elif any(k in text for k in ("戴上","戴帽","头顶","wear","put on")):mode="WEAR"
        elif any(k in text for k in ("耳边","打电话","接电话","ear","call")):mode="EAR"
        elif any(k in text for k in ("放到桌","桌上","地上","拿起","放下","pick up","put down","place on")):
            if "TARGET_A" in targets:mode="PICK_PLACE"
            elif any(k in text for k in ("桌","地上","放下","pick up","put down","place on")):
                raise ValueError("拿放动作需要指定场景目标 A（放置点或初始取物点）")
        elif any(k in text for k in ("喝","吃","亲吻","drink","eat")) and not any(k in text for k in ("口袋","掏出","pocket")):mode="MOUTH_USE"
    if mode not in ("TWO_HAND","TRANSFER","WEAR","EAR","PICK_PLACE","MOUTH_USE"):
        return local_plan(samples,start,end,hand,mode,prompt,blend,turns,distance,height)
    other="LEFT_HAND" if hand=="RIGHT_HAND" else "RIGHT_HAND"
    phases=[]; notes=[]
    def add(i,state,**kw):
        f=start+int(clamp(i,0,n-1))
        if phases and f<=phases[-1]["frame"]:return
        phases.append(dict(frame=f,state=state,blend=blend,**kw))
    if mode=="TWO_HAND":
        add(0,"BOTH_HANDS");notes.append("保持主手接触，另一手的残差将在烘焙后报告")
    elif mode=="TRANSFER":
        ds=average([row.get("hands_distance",1.) for row in samples])
        at=min(range(1,n),key=lambda i:ds[i])
        add(0,hand);add(at,other)
        if ds[at]>.16:notes.append("双手距离偏大，请核对交接帧")
    elif mode=="PICK_PLACE":
        if "TARGET_A" not in targets:raise ValueError("请先设置场景目标 A（桌面、地面或其他接触点）")
        has_b="TARGET_B" in targets
        distances=average([row[hand].get("target_a",1.) for row in samples])
        pickup=min(range(0,max(1,int(n*.65))),key=lambda i:distances[i])
        placing=any(k in text for k in ("放下","放到","桌上","地上","放回","put down","place","return"))
        picking=any(k in text for k in ("拿起","拾起","捡起","取出","pick up","take"))
        if picking or not placing:
            if pickup>0:add(0,"TARGET_A")
            add(pickup,hand)
            if distances[pickup]>.15:notes.append("目标 A 与手的距离偏大，请核对")
        else:add(0,hand);pickup=0
        if placing and pickup<n-1:
            state="TARGET_B" if has_b else "TARGET_A"
            k="target_b" if has_b else "target_a"
            ds=average([row[hand].get(k,1.) for row in samples])
            stop=min(range(max(pickup+1,int(n*.5)),n),key=lambda i:ds[i])
            add(stop,state)
            if ds[stop]>.15:notes.append("放置目标与手距离偏大，请核对")
    else:
        state={"WEAR":"HEAD","EAR":"EAR","MOUTH_USE":"MOUTH"}[mode]
        ds=average([row[hand].get(state.lower(),1.) for row in samples])
        close=min(range(1,n),key=lambda i:ds[i]);threshold=max(.065,ds[close]+.02)
        a=b=close
        while a>1 and ds[a-1]<=threshold:a-=1
        while b<n-1 and ds[b+1]<=threshold:b+=1
        add(0,hand);add(a,state)
        if mode!="WEAR" and b<n-2:add(b+1,hand)
        if ds[close]>.13:notes.append("手未明显靠近目标，请校准目标或修改事件")
    return validate({"summary":mode+"；"+("；".join(notes) or "根据已有骨骼接触轨迹估计"),"phases":phases},start,end,hand)

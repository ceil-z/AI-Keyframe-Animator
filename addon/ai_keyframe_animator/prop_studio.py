"""Universal Prop Interaction Studio 3.3: evaluated skeletal motion -> rigid prop Action.
No video frames are uploaded. Optional LLM plans phase events only.
"""
import json
import math
import threading
import queue
from dataclasses import dataclass
import bpy
import numpy as np
from mathutils import Matrix, Vector, Quaternion, Euler
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty)
from .humanoid_rig import detect_humanoid_rig
from .compat import get_fcurves_for_id
from .prop_planner import validate, universal_plan, phase_indices, smooth, clamp
from .prop_universal import PROFILE_ITEMS, SIZE, SOCKETS, BODY_STATES, semantic_kind, sword_evidence, profile_points
from .prop_dribble import infer_cycles, trajectory, validate_dribble, contact_text
from .preferences import get_addon_preferences
from .llm_client import call_chat_completion, extract_json_from_text

PREFIX = "AIProp:"
CALKEY = "_aiprop_calibration_v1"
MODES = [("AUTO","自动识别描述","本地规则识别道具动作类别"),
         ("HOLD","持续手持 / 挥剑","道具固定在抓握点"),
         ("DRAW","从口袋取出","估计抓取帧并切换空间"),
         ("HARMONICA","掏出并吹奏 / 手到嘴","检测口袋及嘴部接触"),
         ("HOVER","凌空随手 / 御剑","悬浮位置与手势关联，可旋转"),
         ("THROW","抛出并接住","释放与接收之间的弧线"),
         ("DRIBBLE","篮球运球 / 地面反弹","依据实际手部节奏自动匹配连续触地与回弹"),
         ("TWO_HAND","双手持物","刚体双手对齐，主手优先"),
         ("TRANSFER","左右手交接","依据双手接近程度"),
         ("PICK_PLACE","拿起 / 放置","使用场景目标 A/B"),
         ("MOUTH_USE","喝水 / 进食 / 使用嘴部","手到嘴部"),
         ("EAR","耳边使用 / 打电话","手到耳部"),
         ("WEAR","佩戴到头部","手到头顶")]
STATE_ITEMS = [(s,t,"") for s,t in [
    ("RIGHT_HAND","右手"),("LEFT_HAND","左手"),("MOUTH","嘴部"),
    ("POCKET","口袋"),("HOVER","悬浮"),("HEAD","头顶"),("CHEST","胸前"),
    ("BACK","背部"),("EAR","耳侧"),("BODY","身体"),("TARGET_A","场景目标 A"),("TARGET_B","场景目标 B")]]
HAND_ITEMS = STATE_ITEMS[:2]
AXES = {"X":Vector((1,0,0)),"Y":Vector((0,1,0)),"Z":Vector((0,0,1))}
def arm_poll(self,obj): return obj.type=="ARMATURE"
def prop_poll(self,obj): return obj.type in {"MESH","EMPTY","CURVE"} and not obj.get("_aiprop_preview_socket")
def unit(v,fallback):
    return v.normalized() if v.length>1e-7 else fallback.copy()
def frame_at(p,x,y):
    x=unit(x,AXES["X"]); y=y-x*x.dot(y)
    if y.length<1e-6:
        a=min(AXES.values(),key=lambda v:abs(x.dot(v))); y=a-x*x.dot(a)
    y.normalize(); z=x.cross(y).normalized()
    m=Matrix((x,y,z)).transposed().to_4x4();m.translation=p
    return m
def rigid(m):
    q=m.to_quaternion(); o=q.to_matrix().to_4x4();o.translation=m.translation
    return o
def compose(p,q,s):
    return Matrix.Translation(p) @ q.to_matrix().to_4x4() @ Matrix.Diagonal((*s,1.0))
def mix(a,b,t):
    p,q,s=a.decompose();p2,q2,s2=b.decompose()
    if q.dot(q2)<0: q2.negate()
    return compose(p.lerp(p2,t),q.slerp(q2,t),s.lerp(s2,t))
def set_frame(scene,f): scene.frame_set(int(f))
def side_name(state): return "left" if state=="LEFT_HAND" else "right"
def primary(p): return p.hand
def frame_range(p):
    a,b=p.start,p.end
    if b<=a: raise ValueError("结束帧必须大于起始帧")
    if b-a>6000: raise ValueError("单次最多 6001 帧；请分段处理")
    return a,b
def get_rig(p):
    if not p.actor or p.actor.type!="ARMATURE": raise ValueError("请选择角色 Armature 骨架")
    r=detect_humanoid_rig(p.actor)
    if not r: raise ValueError("未识别到完整人形骨架（支持 Mixamo 等原插件已支持的骨架）")
    return r
def check_prop(p, writable=False):
    obj=p.prop
    if not obj: raise ValueError("请选择道具对象")
    if obj==p.actor: raise ValueError("道具不能为角色骨架")
    if obj.type=="MESH" and any(m.type=="ARMATURE" for m in obj.modifiers):
        raise ValueError("请选择独立刚性道具，不要选角色蒙皮网格")
    if obj.parent: raise ValueError("请先 Alt+P → 清除父级并保持变换，选择独立道具根对象")
    if obj.library: raise ValueError("请先将链接道具转换为本地对象")
    if writable:
        if any(not c.mute for c in obj.constraints):
            raise ValueError("道具有活动约束；请先停用约束")
        ad=obj.animation_data
        if ad and (any(not t.mute for t in ad.nla_tracks) or len(ad.drivers)):
            raise ValueError("道具有活动 NLA 或驱动；请使用独立道具或先停用它们")
        if obj.delta_location.length>1e-7 or obj.delta_rotation_euler.length>1e-7 or abs(obj.delta_rotation_quaternion.angle)>1e-7 or (obj.delta_scale-Vector((1,1,1))).length>1e-7:
            raise ValueError("道具存在 Delta Transform；请先清零 Delta 变换")
        if min(obj.scale)<=0: raise ValueError("请先应用镜像或负缩放")
    return obj

def check_target(p,target):
    if target and (target==p.prop or target in p.prop.children_recursive):
        raise ValueError("目标不能是道具本身或其子对象，避免循环依赖")
def active_targets(p):
    return tuple(st for st,ob in (("TARGET_A",p.target_a),("TARGET_B",p.target_b)) if ob)
def source_axes(arm,r):
    """Rest axes in world coordinates; use orthogonal anatomical basis."""
    up=unit(r.up,AXES["Z"]); right=unit(r.right,AXES["X"])
    forward=unit(r.forward,up.cross(right))
    return right,forward,up

def bone_world(arm,pb): return arm.matrix_world @ pb.matrix
def rest_q(arm,name): return (arm.matrix_world @ arm.data.bones[name].matrix_local).to_quaternion()
def snapshots(context,p,rig,frames):
    """Only main Blender thread may call this. Sample evaluated rig incl. NLA/constraints."""
    scene=context.scene; arm=p.actor; old=scene.frame_current; sub=scene.frame_subframe
    names=rig.bones
    for n in ("hips","head","left_hand","right_hand"):
        if n not in names: raise ValueError("缺少骨骼："+n)
    base_right,base_forward,base_up=source_axes(arm,rig)
    head_rest=rest_q(arm,names["head"]); hip_rest=rest_q(arm,names["hips"])
    H=float(rig.height)
    for target in (p.target_a,p.target_b,p.mouth_target,p.pocket_target):
        check_target(p,target)
    data=[]
    try:
        for f in frames:
            set_frame(scene,f); dg=context.evaluated_depsgraph_get(); ev=arm.evaluated_get(dg)
            def pb(n): return ev.pose.bones[n]
            def bpos(n): return ev.matrix_world @ pb(n).head
            hmat=bone_world(ev,pb(names["head"])); hips=bone_world(ev,pb(names["hips"]))
            hq=hmat.to_quaternion() @ head_rest.inverted()
            bq=hips.to_quaternion() @ hip_rest.inverted()
            hr,hf,hu=(hq@x for x in (base_right,base_forward,base_up))
            br,bf,bu=(bq@x for x in (base_right,base_forward,base_up))
            # Offsets are expressed in body-height fractions and editable.
            mouth=hmat.translation+hf*(p.mouth_forward*H)+hu*(p.mouth_up*H)
            sign=1 if p.hand=="RIGHT_HAND" else -1
            pocket=hips.translation+br*(sign*p.pocket_side*H)+bf*(p.pocket_forward*H)+bu*(p.pocket_up*H)
            anchors={"MOUTH":frame_at(mouth,hr,hf),"POCKET":frame_at(pocket,br,bf)}
            headtop=ev.matrix_world@pb(names["head"]).tail
            chest_name=names.get("spine2") or names.get("spine1") or names.get("spine")
            chest=bpos(chest_name) if chest_name else hips.translation+bu*(H*.3)
            anchors.update({"HEAD":frame_at(headtop,hr,hf),
                            "EAR":frame_at(hmat.translation+hr*(sign*H*p.ear_side)+hu*(H*p.ear_up),hr,hf),
                            "CHEST":frame_at(chest+bf*(H*.08),br,bf),
                            "BACK":frame_at(chest-bf*(H*.09),br,bf),
                            "BODY":frame_at(hips.translation,br,bf)})
            for state,target in (("TARGET_A",p.target_a),("TARGET_B",p.target_b),("MOUTH",p.mouth_target),("POCKET",p.pocket_target)):
                if target:
                    anchors[state]=rigid(target.evaluated_get(dg).matrix_world)
            hands={}
            for state in ("RIGHT_HAND","LEFT_HAND"):
                side=side_name(state); bn=names[side+"_hand"]; bone=pb(bn)
                m=bone_world(ev,bone); wrist=m.translation.copy()
                fingers=rig.fingers.get(side,{})
                def base(g):
                    ns=fingers.get(g,[])
                    return bpos(ns[0]) if ns and ev.pose.bones.get(ns[0]) else None
                middle,index,pinky=base("middle"),base("index"),base("pinky")
                along=unit((middle-wrist) if middle is not None else ev.matrix_world@bone.tail-wrist,bu)
                palm=wrist+along*(H*p.palm_offset)
                if middle is not None:
                    palm=wrist.lerp(middle,p.palm_ratio)
                across=unit((index-pinky) if index is not None and pinky is not None else m.to_quaternion()@AXES["X"],br)
                # Thumbward long axis and finger direction define a stable grip frame.
                anchors[state]=frame_at(palm,across,along)
                hands[state]={"palm":palm,"wrist":wrist,"q":m.to_quaternion(),
                              "offset":palm-wrist}
            feet=[]
            for slot in ("left_foot","right_foot","left_toe","right_toe"):
                if slot in names:
                    foot=pb(names[slot])
                    feet.extend([(ev.matrix_world@foot.head).z,(ev.matrix_world@foot.tail).z])
            data.append(dict(frame=f,anchors=anchors,hands=hands,hips=hips.translation.copy(),
                             right=br,forward=bf,up=bu,feet_z=min(feet) if feet else None))
    finally:
        scene.frame_set(old,subframe=sub)
    return data

def features(data,H):
    out=[]
    for i,s in enumerate(data):
        row={"frame":s["frame"],"hands_distance":(s["hands"]["RIGHT_HAND"]["palm"]-s["hands"]["LEFT_HAND"]["palm"]).length/H}
        prev=data[max(0,i-1)]
        for st in ("RIGHT_HAND","LEFT_HAND"):
            palm=s["hands"][st]["palm"]; past=prev["hands"][st]["palm"]
            row[st]={"mouth":(palm-s["anchors"]["MOUTH"].translation).length/H,
                     "pocket":(palm-s["anchors"]["POCKET"].translation).length/H,
                     "speed":(palm-past).length/H,
                     "body":[round((palm-s["hips"]).dot(s[k])/H,4) for k in ("right","forward","up")]}
            for state in ("HEAD","EAR","CHEST","BACK","TARGET_A","TARGET_B"):
                if state in s["anchors"]:row[st][state.lower()]=(palm-s["anchors"][state].translation).length/H
        out.append(row)
    return out

def cal_data(obj):
    try:
        d=json.loads(obj.get(CALKEY,"{}"));return d if isinstance(d,dict) else {}
    except Exception: return {}
def role_key(p):
    return (p.role_text.strip().lower()[:100] or chosen_kind(p))+("|surrogate" if p.placeholder else "")
def cal_key(p,state):
    # New roles store independent calibration; old hand calibrations remain readable for default roles.
    return p.actor.name+"|"+p.hand+"|"+role_key(p)+"|"+state
def cal_matrix(p,state):
    d=cal_data(p.prop)
    raw=d.get(cal_key(p,state))
    if raw is None and not p.role_text.strip() and not p.placeholder:
        raw=d.get(p.actor.name+"|"+p.hand+"|"+state)
    if isinstance(raw,list) and len(raw)==16:
        m=Matrix([raw[i:i+4] for i in range(0,16,4)])
        if all(math.isfinite(v) for v in raw): return m
    return None
def hover_anchor(p,s,phase,H,initial=None):
    hand=s["anchors"][p.hand]
    loc=hand.translation.copy()
    if initial is not None:
        # Amplify gesture relative to actor, not absolute world travel.
        v=loc-s["hips"]; old=initial["anchors"][p.hand].translation-initial["hips"]
        coords=[old.dot(initial[k]) for k in ("right","forward","up")]
        reference=sum((s[k]*a for k,a in zip(("right","forward","up"),coords)),Vector((0,0,0)))
        loc += (v-reference)*(phase["gain"]-1)
    loc+=H*(phase["distance"]*s["forward"]+phase["height"]*s["up"]+phase["side"]*s["right"])
    m=hand.copy(); m.translation=loc
    return m

def mesh_points(obj, limit=30000):
    """Sample local-space mesh vertices; supports multi-mesh Empty roots."""
    chunks=[]
    candidates=[obj]+list(obj.children_recursive)
    for child in candidates:
        if child.type!="MESH" or not child.data.vertices: continue
        n=len(child.data.vertices)
        arr=np.empty(n*3,dtype=np.float32);child.data.vertices.foreach_get("co",arr)
        arr=arr.reshape(-1,3)[::max(1,n//limit) if limit else 1].astype(np.float64)
        if child!=obj:
            m=np.array(obj.matrix_world.inverted_safe()@child.matrix_world)
            arr=arr@m[:3,:3].T+m[:3,3]
        chunks.append(arr)
    if not chunks: return None
    return np.concatenate(chunks,axis=0)

@dataclass
class Geometry:
    basis: object
    center: object
    grip_right: object
    grip_left: object
    mouth: object
    scale: object
    kind: str
    length: float
    points: object = None
    evidence: object = None
    explicit: object = None

SOCKET_KEY="_aiprop_socket_profiles_v2"
def socket_store(p):
    try:
        raw=json.loads(p.prop.get(SOCKET_KEY,"{}"))
        return raw if isinstance(raw,dict) else {}
    except Exception:return {}
def saved_sockets(p):
    stored=socket_store(p).get(role_key(p),{})
    return {k:Vector(v) for k,v in stored.items() if k in SOCKETS and k!="AUTO"
            and isinstance(v,list) and len(v)==3 and all(isinstance(x,(int,float)) and math.isfinite(x) for x in v)}
def geometry(p,H,kind):
    """Mesh evidence plus editable persistent object-local sockets."""
    obj=p.prop
    original_scale=obj.matrix_world.decompose()[2].copy()
    if min(original_scale)<=0:raise ValueError("不支持负缩放")
    scale=original_scale.copy();pts=mesh_points(obj);explicit=saved_sockets(p)
    evidence={"ok":False,"reason":"无网格"}
    if pts is None or len(pts)<3:
        if p.auto_scale:raise ValueError("无网格可自动定标；关闭自动缩放后使用自定义接触点")
        B=Matrix.Identity(3);points={k:Vector((0,0,0)) for k in SOCKETS if k!="AUTO"};L=0.
    else:
        from .prop_geometry import estimate
        up_local=obj.matrix_world.to_quaternion().inverted()@AXES["Z"]
        geom_kind=kind if kind in ("SWORD","HARMONICA") and not p.placeholder else "GENERIC"
        basis,mid,gr,gl,use,L=estimate(pts,original_scale,geom_kind,up_local)
        if kind=="VESSEL" and not p.placeholder:
            # Treat source upright axis as semantic top; choose a transverse major direction.
            z=np.array(up_local,dtype=float);z/=np.linalg.norm(z)
            a=basis[:,0]-z*np.dot(basis[:,0],z)
            if np.linalg.norm(a)<1e-5:
                a=np.array([1.,0.,0.]);a-=z*np.dot(a,z)
                if np.linalg.norm(a)<1e-5:a=np.cross(z,[0.,1.,0.])
            x=a/np.linalg.norm(a);y=np.cross(z,x);basis=np.column_stack((x,y,z))
        coords=(pts*np.array(original_scale))@basis
        lo=coords.min(axis=0);hi=coords.max(axis=0);mid=(lo+hi)*.5
        if kind=="VESSEL" and not p.placeholder:L=float(max(hi-lo))
        if kind=="SWORD" and not p.placeholder:evidence=sword_evidence(pts,original_scale)
        if p.auto_scale:scale*=H*(p.size_ratio if p.size_ratio>0 else SIZE[kind])/max(L,1e-7)
        raw=profile_points(basis,mid,gr,gl,use,lo,hi,kind,p.placeholder)
        points={k:Vector((basis@v)/np.array(original_scale)) for k,v in raw.items()}
        B=Matrix(basis.tolist())
    points.update(explicit)
    if kind=="SWORD" and not p.placeholder:
        # One manually specified handle can serve either hand; separate overrides still win.
        if "GRIP_R" in explicit and "GRIP_L" not in explicit:points["GRIP_L"]=points["GRIP_R"].copy();explicit["GRIP_L"]=points["GRIP_L"]
        if "GRIP_L" in explicit and "GRIP_R" not in explicit:points["GRIP_R"]=points["GRIP_L"].copy();explicit["GRIP_R"]=points["GRIP_R"]
    return Geometry(B,points["CENTER"],points["GRIP_R"],points["GRIP_L"],points["USE"],scale,kind,L,points,evidence,set(explicit))

def chosen_kind(p):
    if p.kind!="AUTO":return p.kind
    if p.role_text.strip():return semantic_kind(p.role_text)
    k=semantic_kind(p.prompt)
    if k!="GENERIC":return k
    if p.mode=="HARMONICA":return "HARMONICA"
    return semantic_kind(p.prop.name)
def socket_for(state,requested):
    if requested!="AUTO":return requested
    return {"RIGHT_HAND":"GRIP_R","LEFT_HAND":"GRIP_L","MOUTH":"USE","EAR":"USE","HEAD":"BASE",
            "TARGET_A":"BASE","TARGET_B":"BASE"}.get(state,"CENTER")
def adjust_anchor(anchor,ph,H):
    m=anchor.copy()
    m.translation=anchor.translation+anchor.to_3x3()@Vector(ph["offset"])*H
    return m@Euler(tuple(math.radians(x) for x in ph["rotation_deg"]),"XYZ").to_matrix().to_4x4()
def matrix_for_anchor(anchor,g,point):
    # B maps the source geometric axes to local mesh space; source scale already included.
    R=anchor.to_3x3()@g.basis.transposed()
    sc=Matrix.Diagonal((*g.scale,1.))
    m=R.to_4x4()@sc
    m.translation=anchor.translation-(m.to_3x3()@point)
    return m
def rotate_center(m,center,axis,angle,basis=None):
    if abs(angle)<1e-10: return m
    p,q,s=m.decompose(); fixed=m@center
    spin=unit(basis@AXES[axis],AXES[axis]) if basis is not None else AXES[axis]
    out=compose(p,q@Quaternion(spin,angle),s)
    out.translation=fixed-out.to_3x3()@center
    return out
def grip_point(g,state):
    return g.grip_left if state=="LEFT_HAND" else g.grip_right

class Solver:
    def __init__(self,p,data,rig,plan,initial_world):
        self.p=p;self.data=data;self.H=rig.height;self.plan=plan["phases"]
        self.a=data[0]["frame"];self.b=data[-1]["frame"]
        self.world=initial_world.copy()
        self.g=geometry(p,self.H,chosen_kind(p))
        self.cal={s:cal_matrix(p,s) for s,_label,_desc in STATE_ITEMS}
        for ph in self.plan:
            st=ph["state"]
            if ph["socket"] in ("CUSTOM_A","CUSTOM_B") and ph["socket"] not in self.g.explicit:
                raise ValueError("计划使用未保存的 "+ph["socket"]+"，请先设置自定义接触点。")
            if st in ("TARGET_A","TARGET_B") and st not in self.data[0]["anchors"]:
                raise ValueError("计划需要尚未指定的 "+st)
            if st in ("RIGHT_HAND","LEFT_HAND","BOTH_HANDS") and self.g.kind=="SWORD" and not p.placeholder:
                used=("GRIP_R","GRIP_L") if st=="BOTH_HANDS" else (socket_for(st,ph["socket"]),)
                if any(k not in ("GRIP_R","GRIP_L") and k not in self.g.explicit for k in used):
                    raise ValueError("持剑必须使用已识别的剑柄点或人工保存的接触点，禁止自动使用剑身中心。")
                if any(k in ("GRIP_R","GRIP_L") for k in used) and not self.g.evidence.get("ok") and not all(k in self.g.explicit for k in used) and not (st!="BOTH_HANDS" and self.cal.get(st) is not None and ph["socket"]=="AUTO"):
                    raise ValueError("未发现可靠剑格/剑柄证据。请预览并保存抓握点，或明确启用替身模式；不会默认抓刀口。")
        self.dual_error=0.;self.dual_frames=0
        # Calibrations may override automatic scale; users should calibrate at the same scale.
        scales=[m.decompose()[2] for m in self.cal.values() if m is not None]
        if scales:
            self.g.scale=scales[0].copy()
            if any((v-scales[0]).length>max(1e-5,scales[0].length*.02) for v in scales):
                raise ValueError("校准记录的道具缩放不一致；请以同一缩放重新记录各状态")
    def sample(self,f):return self.data[int(clamp(f,self.a,self.b))-self.a]
    def pose(self,i,f):
        ph=self.plan[i];state=ph["state"];s=self.sample(f);g=self.g
        if state=="WORLD":
            # Offset in initial object's orientation; freeze world position by design.
            p0,q0,sc0=self.world.decompose()
            center=self.world@g.center
            rot=q0@Euler(tuple(math.radians(x) for x in ph["rotation_deg"]),"XYZ").to_quaternion()
            m=compose(p0,rot,g.scale)
            m.translation=center+q0@Vector(ph["offset"])*self.H-m.to_3x3()@g.center
            return m
        if state=="BOTH_HANDS":
            primary=self.p.hand;secondary="LEFT_HAND" if primary=="RIGHT_HAND" else "RIGHT_HAND"
            a=s["anchors"][primary];b=s["anchors"][secondary]
            pa=grip_point(g,primary);pb=grip_point(g,secondary)
            # Rotate around the exact primary contact to minimize residual at the other hand.
            m=matrix_for_anchor(a,g,pa)
            v=m.to_3x3()@(pb-pa);w=b.translation-a.translation
            if v.length<1e-6:raise ValueError("双手接触点重合；请分别设置 GRIP_R 与 GRIP_L")
            if w.length>1e-6:
                q=v.rotation_difference(w)
                loc,rot,sc=m.decompose()
                m=compose(loc,q@rot,sc);m.translation=a.translation-m.to_3x3()@pa
            return m
        if state=="FLIGHT":
            end=self.plan[i+1]["frame"];start=ph["frame"];t=clamp((f-start)/(end-start),0,1)
            a=self.pose(i-1,start);b=self.pose(i+1,end)
            # Exact release/catch transforms; spin around geometry center, not object origin.
            m=mix(a,b,t); goal=(a@g.center).lerp(b@g.center,t)
            goal+=AXES["Z"]*(4*t*(1-t)*ph["arc"]*self.H)
            m.translation=goal-m.to_3x3()@g.center
            return rotate_center(m,g.center,ph["spin_axis"],2*math.pi*ph["turns"]*t,g.basis)
        if state=="HOVER":
            anchor=hover_anchor(self.p,s,ph,self.H,self.sample(ph["frame"]))
            radius=self.p.hover_smooth
            if radius:
                first=ph["frame"]; last=self.plan[i+1]["frame"] if i+1<len(self.plan) else self.b
                offsets=range(-radius,radius+1)
                weights=[radius+1-abs(k) for k in offsets]
                point=Vector((0,0,0))
                for k,w in zip(offsets,weights):
                    other=self.sample(int(clamp(f+k,first,last)))
                    point+=w*hover_anchor(self.p,other,ph,self.H,self.sample(first)).translation
                anchor.translation=point/sum(weights)
            anchor=adjust_anchor(anchor,ph,self.H)
            m=anchor@self.cal[state] if self.cal[state] is not None and ph["socket"]=="AUTO" else matrix_for_anchor(anchor,g,g.points[socket_for(state,ph["socket"])])
            last=(self.plan[i+1]["frame"] if i+1<len(self.plan) else self.b)
            t=clamp((f-ph["frame"])/max(1,last-ph["frame"]),0,1)
            return rotate_center(m,g.center,ph["spin_axis"],2*math.pi*ph["turns"]*t,g.basis)
        if ph["freeze"]:s=self.sample(ph["frame"])
        anchor=adjust_anchor(s["anchors"][state],ph,self.H)
        if self.cal.get(state) is not None and ph["socket"]=="AUTO" and socket_for(state,"AUTO") not in g.explicit:
            return anchor@self.cal[state]
        return matrix_for_anchor(anchor,g,g.points[socket_for(state,ph["socket"])])
    def evaluate(self):
        result=[]
        for f in range(self.a,self.b+1):
            i,j,t=phase_indices(self.plan,f)
            m=self.pose(i,f)
            if j is not None:m=mix(m,self.pose(j,f),t)
            # The weight is useful for optional hand-contact correction.
            w=(1. if self.plan[i]["state"]=="MOUTH" else 0.)
            if j is not None:w=w*(1-t)+(1. if self.plan[j]["state"]=="MOUTH" else 0.)*t
            if self.plan[i]["state"]=="BOTH_HANDS" and j is None:
                secondary="LEFT_HAND" if self.p.hand=="RIGHT_HAND" else "RIGHT_HAND"
                err=(m@grip_point(self.g,secondary)-self.sample(f)["anchors"][secondary].translation).length/self.H
                self.dual_error=max(self.dual_error,err);self.dual_frames+=1
            result.append((f,m,w))
        return result

def linearize(obj):
    for fc in get_fcurves_for_id(obj):
        for k in fc.keyframe_points:k.interpolation="LINEAR"
        fc.update()
def key_transforms(obj,rows,name):
    """Dedicated object Action; restore old Action/slot on failure."""
    ad=obj.animation_data_create()
    old=ad.action; oldslot=getattr(ad,"action_slot",None)
    original=obj.matrix_world.copy();oldmode=obj.rotation_mode
    if old:old.use_fake_user=True
    ad.action=None
    prev=None
    try:
        obj.rotation_mode="QUATERNION"
        for f,m,*_ in rows:
            pos,q,sc=m.decompose()
            if prev is not None and prev.dot(q)<0:q.negate()
            prev=q.copy()
            obj.location=pos;obj.rotation_quaternion=q;obj.scale=sc
            for path in ("location","rotation_quaternion","scale"):
                if not obj.keyframe_insert(data_path=path,frame=f,group="Prop Motion"):
                    raise RuntimeError("无法插入关键帧: "+path)
        action=ad.action
        if action is None:raise RuntimeError("未能创建道具 Action")
        action.name=name; action.use_fake_user=True
        action["_aiprop_previous_action"]=old.name if old else ""
        action["_aiprop_previous_rotation_mode"]=oldmode
        action["_aiprop_previous_matrix"]=[float(x) for row in original for x in row]
        action["_aiprop_previous_slot"]=getattr(oldslot,"identifier","") if oldslot else ""
        linearize(obj)
        return action
    except Exception:
        failed=ad.action
        ad.action=old
        if oldslot is not None and hasattr(ad,"action_slot"):
            try:ad.action_slot=oldslot
            except Exception:pass
        obj.rotation_mode=oldmode;obj.matrix_world=original
        if failed and failed!=old:
            try:bpy.data.actions.remove(failed)
            except Exception:pass
        raise

def managed_constraints(arm):
    return [(pb,c) for pb in arm.pose.bones for c in pb.constraints if c.name.startswith(PREFIX)]
def delete_ik(arm):
    targets=set()
    for pb,c in managed_constraints(arm):
        t=getattr(c,"target",None)
        if t and t.get("_aiprop_ik_target"):targets.add(t)
        try:c.driver_remove("influence")
        except Exception:pass
        pb.constraints.remove(c)
    for t in targets:
        if t.name in bpy.data.objects:
            ac=t.animation_data.action if t.animation_data else None
            bpy.data.objects.remove(t,do_unlink=True)
            if ac and ac.users==0:bpy.data.actions.remove(ac)
def driver_weight(c,target):
    fc=c.driver_add("influence");d=fc.driver;d.type="AVERAGE"
    v=d.variables.new();v.name="weight";v.type="SINGLE_PROP"
    v.targets[0].id=target;v.targets[0].data_path='["contact_weight"]'

def install_ik(context,p,rig,solver,rows):
    """Optional non-destructive two-bone wrist IK while the prop is at the mouth."""
    if not any(w>1e-6 for _,_,w in rows):return "（计划无嘴部阶段，未启用 IK）"
    arm=p.actor; side=side_name(p.hand)
    hand=arm.pose.bones[rig.bones[side+"_hand"]]
    fore=hand.parent
    if not fore or not fore.parent:raise ValueError("手腕缺少连续的前臂/上臂父级")
    if (fore.tail-hand.head).length>max(1e-5,fore.length*.15):
        raise ValueError("前臂末端与手腕不相连，不适用自动两骨 IK")
    for pb in (hand,fore,fore.parent):
        if any(not c.mute and c.influence>1e-5 for c in pb.constraints):
            raise ValueError("手臂已存在活动约束；请关闭自动 IK 或使用 FK 动捕骨架")
    # Calibrated hand pose defines the precise local point to be constrained.
    local=grip_point(solver.g,p.hand)
    handcal=solver.cal[p.hand]
    if handcal is not None:local=handcal.inverted_safe().translation
    target=bpy.data.objects.new(PREFIX+"Wrist "+arm.name+" "+side,None)
    context.scene.collection.objects.link(target)
    target.empty_display_type="PLAIN_AXES";target.empty_display_size=rig.height*.025
    target.hide_render=True;target["_aiprop_ik_target"]=True;target["_aiprop_prop"]=p.prop.name;target["contact_weight"]=0.
    targets=[target]
    try:
        keyrows=[]; max_err=0.
        for f,m,w in rows:
            s=solver.sample(f);h=s["hands"][p.hand]
            goal=m@local-h["offset"]
            # IK influence supplies the smooth blend. Do not pre-blend goal again.
            mat=compose(goal,h["q"],Vector((1,1,1)))
            keyrows.append((f,mat))
            max_err=max(max_err,((m@local)-h["palm"]).length*w)
        key_transforms(target,keyrows,PREFIX+"Wrist Contact")
        target["contact_weight"]=0.;target.keyframe_insert(data_path='["contact_weight"]',frame=rows[0][0]-1)
        for f,m,w in rows:
            target["contact_weight"]=w;target.keyframe_insert(data_path='["contact_weight"]',frame=f)
        target["contact_weight"]=0.;target.keyframe_insert(data_path='["contact_weight"]',frame=rows[-1][0]+1)
        linearize(target)
        ik=fore.constraints.new("IK");ik.name=PREFIX+"Mouth wrist IK"
        ik.target=target;ik.chain_count=2;ik.use_stretch=False;ik.use_rotation=False
        driver_weight(ik,target)
        rot=hand.constraints.new("COPY_ROTATION");rot.name=PREFIX+"Keep mocap wrist rotation"
        rot.target=target;rot.target_space="WORLD";rot.owner_space="WORLD";rot.mix_mode="REPLACE"
        driver_weight(rot,target)
        return "；已添加可移除的单手 IK 修正（原始最大偏差 %.1f%% 身高）"%(100*max_err/rig.height)
    except Exception:
        delete_ik(arm)
        for t in targets:
            try:
                if t.name in bpy.data.objects:bpy.data.objects.remove(t,do_unlink=True)
            except ReferenceError:pass
        raise

def write_plan(p,plan):
    p.plan_json=json.dumps(plan,ensure_ascii=False,indent=2)
    p.status=plan.get("summary","已生成阶段计划")
def checked_plan(p):
    a,b=frame_range(p)
    if not p.plan_json.strip():raise ValueError("先生成阶段计划或载入 JSON")
    return validate(json.loads(p.plan_json),a,b,p.hand)
def err(op,p,e):
    p.status=str(e);op.report({"ERROR"},str(e)[:500]);return {"CANCELLED"}

class AIPropSettings(bpy.types.PropertyGroup):
    actor: PointerProperty(name="角色骨架",type=bpy.types.Object,poll=arm_poll)
    prop: PointerProperty(name="道具 / 根对象",type=bpy.types.Object,poll=prop_poll)
    prompt: StringProperty(name="道具动作描述（可留空）",default="")
    mode: EnumProperty(name="动作模板",items=MODES,default="AUTO")
    dribble_auto_hand: BoolProperty(name="自动识别运球手",default=True)
    dribble_floor_mode: EnumProperty(name="运球地面",items=[("AUTO","自动估计（脚部）","从动作脚部估计水平地面，接近零时使用 Z=0"),("Z","指定世界 Z","使用固定水平地面高度"),("OBJECT","地面对象","静态网格的最高 Z，或 Empty 原点 Z")],default="AUTO")
    dribble_ground_z: FloatProperty(name="地面世界 Z",default=0.,soft_min=-5.,soft_max=5.,precision=4)
    dribble_ground_obj: PointerProperty(name="地面对象 / Empty",type=bpy.types.Object)
    dribble_amplitude: FloatProperty(name="最小手部摆幅 / 身高",default=.035,min=.008,max=.25,precision=3)
    dribble_palm_depth: FloatProperty(name="掌面向下偏移 / 身高",default=.006,min=-.05,max=.08,precision=3)
    role_text: StringProperty(name="道具语义（实际用途）",default="",description="如宝剑、杯子、手机；留空则从动作描述推断")
    placeholder: BoolProperty(name="替身模型（外形与用途不一致）",default=False,description="如用口琴模拟手机或宝剑；不声称识别不存在的剑柄")
    kind: EnumProperty(name="几何分析类型",items=[("AUTO","自动","依据语义/文字")]+PROFILE_ITEMS,default="AUTO")
    target_a: PointerProperty(name="场景目标 A",type=bpy.types.Object)
    target_b: PointerProperty(name="场景目标 B",type=bpy.types.Object)
    mouth_target: PointerProperty(name="嘴部覆盖锚点",type=bpy.types.Object)
    pocket_target: PointerProperty(name="口袋覆盖锚点",type=bpy.types.Object)
    ear_side: FloatProperty(name="耳侧横向 / 身高",default=.055,min=0,max=.5,precision=3)
    ear_up: FloatProperty(name="耳侧高度 / 身高",default=.06,min=-.3,max=.5,precision=3)
    socket_role: EnumProperty(name="接触点",items=[(k,k,"") for k in SOCKETS if k!="AUTO"],default="GRIP_R")
    anchor_bone: StringProperty(name="自定义骨骼名称",default="")
    socket_info: StringProperty(name="接触点分析",default="先预览接触点，必要时移动后保存。")
    hand: EnumProperty(name="主手 / 口袋侧",items=HAND_ITEMS,default="RIGHT_HAND")
    start: IntProperty(name="起始帧",default=1,min=-100000,max=1000000)
    end: IntProperty(name="结束帧",default=120,min=-100000,max=1000000)
    blend: IntProperty(name="接触过渡帧",default=6,min=0,max=120)
    auto_scale: BoolProperty(name="自动适配模型尺寸",default=True)
    size_ratio: FloatProperty(name="长度 / 身高（0=预设）",default=0,min=0,max=3,precision=3)
    distance: FloatProperty(name="悬浮前向距离 / 身高",default=.22,min=-1,max=2,precision=3)
    height: FloatProperty(name="悬浮高度 / 身高",default=.10,min=-1,max=2,precision=3)
    turns: FloatProperty(name="旋转圈数",default=1,min=-20,max=20)
    hover_smooth: IntProperty(name="悬浮轨迹平滑半径（帧）",default=2,min=0,max=12)
    mouth_forward: FloatProperty(name="嘴部前移 / 身高",default=.055,min=-.2,max=.3,precision=3)
    mouth_up: FloatProperty(name="嘴部上移 / 身高",default=.025,min=-.2,max=.3,precision=3)
    pocket_side: FloatProperty(name="口袋侧移 / 身高",default=.10,min=0,max=.4,precision=3)
    pocket_forward: FloatProperty(name="口袋前移 / 身高",default=.055,min=-.3,max=.3,precision=3)
    pocket_up: FloatProperty(name="口袋上移 / 身高",default=-.065,min=-.3,max=.3,precision=3)
    palm_ratio: FloatProperty(name="掌心位置（腕到指根比例）",default=.65,min=0,max=1.5)
    palm_offset: FloatProperty(name="无指骨时掌心偏移 / 身高",default=.035,min=0,max=.2,precision=3)
    calibrate_state: EnumProperty(name="记录状态",items=STATE_ITEMS,default="RIGHT_HAND")
    use_ik: BoolProperty(name="嘴部接触时修正主手腕（可移除 IK）",default=False)
    advanced: BoolProperty(name="高级锚点 / 校准 / IK",default=False)
    plan_json: StringProperty(name="道具事件 JSON",default="")
    plan_text: PointerProperty(name="计划文本",type=bpy.types.Text)
    status: StringProperty(name="状态",default="先绑定角色与道具，再生成事件计划。")

class AIPROP_OT_select(bpy.types.Operator):
    bl_idname="ai_prop.bind_selection";bl_label="从选中对象绑定";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        selected=list(context.selected_objects); active=context.view_layer.objects.active
        arms=[o for o in selected if o.type=="ARMATURE"]
        if not arms:
            for o in selected:
                a=o.find_armature() if o.type=="MESH" else None
                if a and a not in arms: arms.append(a)
        if len(arms)>1:return err(self,p,ValueError("选中了多个角色骨架，请在下方手动指定"))
        arm=arms[0] if arms else p.actor
        if arm:p.actor=arm
        props=[o for o in selected if o.type in {"MESH","CURVE","EMPTY"} and o!=arm and
               (o.type!="MESH" or o.find_armature() is None) and o.parent is None]
        if len(props)==1:p.prop=props[0]
        elif active in props:p.prop=active
        elif len(props)>1:return err(self,p,ValueError("选中了多个道具，请手动选择一个"))
        else:return err(self,p,ValueError("请选中一个独立道具，或用下方对象选择器指定"))
        if not p.actor or not p.prop:return err(self,p,ValueError("请同时选择角色骨架与一个独立道具"))
        p.status="绑定："+p.actor.name+" + "+p.prop.name
        return {"FINISHED"}

class AIPROP_OT_range(bpy.types.Operator):
    bl_idname="ai_prop.sync_range";bl_label="使用角色动作 / 场景范围"
    def execute(self,context):
        p=context.scene.ai_prop_studio;scene=context.scene
        ad=p.actor.animation_data if p.actor else None
        if ad and ad.action and not any(not t.mute for t in ad.nla_tracks):
            a,b=ad.action.frame_range;p.start=math.floor(a);p.end=math.ceil(b)
        else:p.start=scene.frame_start;p.end=scene.frame_end
        p.status=f"使用帧 {p.start}–{p.end}"
        return {"FINISHED"}


def dribble_intent(p):
    """Only attempt automatic dribbling for ball semantics, not an explicit different action."""
    if p.mode=="DRIBBLE":return "EXPLICIT"
    if p.mode!="AUTO" or chosen_kind(p)!="BALL":return ""
    text=p.prompt.strip().lower()
    if any(k in text for k in ("运球","拍球","拍打","反弹","弹地","dribbl","bounce")):return "EXPLICIT"
    if any(k in text for k in ("双手","两手","捧","抱","投篮","投掷","抛","扔","接住","传球","换手","踢","悬浮","拿起","放下","both hands","hold","throw","shoot","catch","pass","pick","place","kick","hover")):return ""
    # A label alone is enough to try recognition. A name is not proof of a dribble.
    return "AUTO"

def dribble_floor(context,p,rig,data):
    if p.dribble_floor_mode=="Z":return float(p.dribble_ground_z)
    if p.dribble_floor_mode=="OBJECT":
        o=p.dribble_ground_obj
        if not o:raise ValueError("请指定静态地面对象或地面 Empty")
        check_target(p,o)
        if o==p.actor or o.find_armature()==p.actor:raise ValueError("地面不能是角色")
        ev=o.evaluated_get(context.evaluated_depsgraph_get())
        if ev.type=="EMPTY":return float(ev.matrix_world.translation.z)
        if ev.type!="MESH":raise ValueError("地面对象必须为 Mesh 或 Empty")
        return max((ev.matrix_world@Vector(v)).z for v in ev.bound_box)
    feet=[r["feet_z"] for r in data if r.get("feet_z") is not None]
    z=float(np.quantile(feet,.10)) if feet else float(rig.rest_floor_z)
    return 0. if abs(z)<=.025*rig.height else z

def dribble_shape(p,rig,world):
    """Use all source mesh vertices for static-orientation support on a horizontal plane."""
    g=geometry(p,rig.height,"BALL")
    points=mesh_points(p.prop,limit=None)
    if points is None or len(points)<3:raise ValueError("运球需要独立刚性网格或包含网格的根对象")
    q=world.to_quaternion()
    if not np.isfinite(points).all():raise ValueError("道具有无效网格顶点")
    transformed=((points-np.array(g.center))*np.array(g.scale))@np.array(q.to_matrix()).T
    lower=float(transformed[:,2].min());upper=float(transformed[:,2].max())
    total=upper-lower
    if not math.isfinite(total) or total<1e-7:raise ValueError("球的实际垂直厚度无效")
    # Use horizontal position of top contact patch, so a non-spherical proxy contacts at its actual top.
    near=transformed[transformed[:,2]>=upper-max(1e-7,total*.002)]
    top=near.mean(axis=0)
    return g,q,lower,upper,Vector((float(top[0]),float(top[1]),0.))

def dribble_inputs(p,rig,data,hand,floor,top_offset):
    H=rig.height
    z=[];relative=[];xy=[]
    for row in data:
        palm=row["hands"][hand]["palm"]
        z.append(float(palm.z-floor-H*p.dribble_palm_depth))
        relative.append(float((palm.z-row["hips"].z)/H))
        xy.append((float(palm.x-top_offset.x),float(palm.y-top_offset.y)))
    return z,relative,xy

def local_interaction_plan(context,p,rig,data,world):
    a,b=data[0]["frame"],data[-1]["frame"]
    intent=dribble_intent(p)
    if intent:
        H=rig.height;fps=context.scene.render.fps/context.scene.render.fps_base
        floor=dribble_floor(context,p,rig,data)
        g,q,lo,hi,top=dribble_shape(p,rig,world)
        options=("RIGHT_HAND","LEFT_HAND") if p.dribble_auto_hand else (p.hand,)
        best=None
        for hand in options:
            z,rel,xy=dribble_inputs(p,rig,data,hand,floor,top)
            cycles,quality=infer_cycles([v/H for v in z],rel,fps,(hi-lo)/H,p.dribble_amplitude)
            key=(len(cycles),quality,hand==p.hand)
            if best is None or key>best[0]:best=(key,hand,cycles)
        _,hand,cycles=best
        enough=len(cycles)>=(1 if intent=="EXPLICIT" else 2)
        if enough:
            cycles=[{k:v+a for k,v in c.items()} for c in cycles]
            label="右手" if hand=="RIGHT_HAND" else "左手"
            summary=f"检测到{label} {len(cycles)} 个完整运球周期；地面 Z={floor:.4f}。释放→触地→接回："+contact_text(cycles)
            return validate({"summary":summary,"dribble":{"hand":hand,"cycles":cycles}},a,b,p.hand)
        if intent=="EXPLICIT":
            raise ValueError("未检测到可信的完整运球周期。请检查帧范围、球尺寸/地面，或降低最小手部摆幅；也可在计划 JSON 指定释放/触地/接回帧。")
        # Object label alone is ambiguous; don't pretend that an idle hand is dribbling.
        return validate({"summary":"球类语义已识别，但未检测到至少两个可信连续运球周期；暂按手持处理。若确为运球，请选运球模板并检查地面、手部动作。",
                         "phases":[{"frame":a,"state":p.hand}]},a,b,p.hand)
    return universal_plan(features(data,rig.height),a,b,p.hand,p.mode,p.prompt,p.blend,p.turns,p.distance,p.height,active_targets(p))

def bake_dribble(context,p,rig,data,world,plan):
    floor=dribble_floor(context,p,rig,data)
    g,q,lo,hi,top=dribble_shape(p,rig,world)
    hand=plan["dribble"]["hand"];cycles=plan["dribble"]["cycles"]
    z,relative,xy=dribble_inputs(p,rig,data,hand,floor,top)
    fps=context.scene.render.fps/context.scene.render.fps_base
    H=rig.height
    # Gravity normalized to a 1.7 m reference character; units may not be metres.
    path,diagnostic=trajectory(z,xy,data[0]["frame"],data[-1]["frame"],cycles,hi-lo,fps,5.77*H)
    rows=[]
    for frame,x,y,bottom in path:
        center=Vector((x,y,floor+bottom-lo))
        m=compose(center,q,g.scale)
        m.translation=center-m.to_3x3()@g.center
        if not all(math.isfinite(v) for rr in m for v in rr):raise ValueError("运球求解得到无效矩阵")
        rows.append((frame,m,0.))
    action=key_transforms(p.prop,rows,"AI Prop | Dribble | "+p.prop.name)
    action["_aiprop_dribble"]=json.dumps(plan["dribble"],ensure_ascii=False)
    action["_aiprop_ground_z"]=floor
    warn=[]
    if diagnostic["max_vertical_overlap"]>.015*H:
        warn.append("球顶与手高度最大重叠 %.1f%% 身高（保守提示，非碰撞检测）"%(100*diagnostic["max_vertical_overlap"]/H))
    if diagnostic["ground_clamped_frames"]:
        warn.append("有 %d 帧手部过低，优先避免球穿地"%diagnostic["ground_clamped_frames"])
    if diagnostic["min_gravity_ratio"]<.95 or diagnostic["max_bounce_speed_ratio"]>1.05:
        warn.append("为匹配动捕节奏已调整反弹曲线；不保证真实重力/恢复系数")
    if p.placeholder:warn.append("替身模型，按实际网格上下边界处理")
    if p.use_ik:warn.append("运球不启用嘴部 IK；角色动作不改写")
    p.status=f"已烘焙 {len(cycles)} 次运球，{len(rows)} 帧，地面 Z={floor:.4f}；"+"；".join(warn)
    return action

class AIPROP_OT_plan(bpy.types.Operator):
    bl_idname="ai_prop.local_plan";bl_label="本地检测接触 / 生成计划";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            check_prop(p);r=get_rig(p);a,b=frame_range(p)
            world=p.prop.matrix_world.copy()
            data=snapshots(context,p,r,range(a,b+1))
            plan=local_interaction_plan(context,p,r,data,world)
            write_plan(p,plan);return {"FINISHED"}
        except Exception as e:return err(self,p,e)

def planning_signature(p):
    return (p.actor.name if p.actor else "",p.prop.name if p.prop else "",p.start,p.end,p.hand,
            p.prompt,p.mode,p.kind,p.role_text,p.placeholder,p.dribble_auto_hand,p.dribble_floor_mode,p.dribble_ground_z,p.dribble_amplitude,p.dribble_palm_depth,
            tuple(x.name if x else "" for x in (p.target_a,p.target_b,p.mouth_target,p.pocket_target,p.dribble_ground_obj)))

class AIPROP_OT_ai(bpy.types.Operator):
    bl_idname="ai_prop.ai_plan";bl_label="AI 文本导演（仅生成阶段计划）"
    _timer=None
    def invoke(self,context,event):
        p=context.scene.ai_prop_studio
        try:
            check_prop(p);r=get_rig(p);a,b=frame_range(p)
            if dribble_intent(p):
                world=p.prop.matrix_world.copy()
                data=snapshots(context,p,r,range(a,b+1))
                write_plan(p,local_interaction_plan(context,p,r,data,world))
                self.report({"INFO"},"球类运球使用本地节奏分析，无需 API")
                return {"FINISHED"}
            prefs=get_addon_preferences(context)
            if not prefs:raise ValueError("未找到原插件的 API 偏好设置")
            cfg=prefs.build_llm_config()
            cfg.max_tokens=min(cfg.max_tokens,4096)
            data=snapshots(context,p,r,range(a,b+1));feat=features(data,r.height)
            base=universal_plan(feat,a,b,p.hand,p.mode,p.prompt,p.blend,p.turns,p.distance,p.height,active_targets(p))
            stride=max(1,math.ceil(len(feat)/100))
            keep=set(range(0,len(feat),stride))|{len(feat)-1}
            for ph in base["phases"]:keep.add(ph["frame"]-a)
            samples=[feat[i] for i in sorted(keep)]
            for row in samples:
                for state in ("RIGHT_HAND","LEFT_HAND"):
                    for k in ("mouth","pocket","speed"):row[state][k]=round(row[state][k],4)
            geom=geometry(p,r.height,chosen_kind(p))
            payload={"description":p.prompt,"prop_role":p.role_text,"prop_kind":chosen_kind(p),"placeholder":p.placeholder,
                     "geometry_evidence":geom.evidence,"available_targets":list(active_targets(p)),
                     "saved_socket_roles":sorted(geom.explicit),"mode":p.mode,
                     "start":a,"end":b,"primary_hand":p.hand,
                     "fps":context.scene.render.fps/context.scene.render.fps_base,
                     "local_candidate":base,"observations":samples}
            sys=("You plan rigid prop contact phases from actual evaluated character motion. "
                 "Return ONLY JSON {\"summary\":\"Chinese summary\",\"phases\":[{\"frame\":1,\"state\":\"RIGHT_HAND\",\"blend\":0}]}. "
                 "Allowed states: RIGHT_HAND, LEFT_HAND, BOTH_HANDS, POCKET, MOUTH, HEAD, EAR, CHEST, BACK, BODY, TARGET_A, TARGET_B, HOVER, FLIGHT, WORLD. "
                 "TARGET_A/B only when listed in available_targets; BODY follows hips. "
                 "Each phase may specify socket AUTO,GRIP_R,GRIP_L,USE,BASE,CENTER,CUSTOM_A,CUSTOM_B; use CUSTOM only if saved. "
                 "Optional offset [x,y,z] fractions of height in target-anchor axes, rotation_deg [x,y,z] local XYZ Euler degrees, freeze true for fixed target-at-phase-start. "
                 "BOTH_HANDS requires distinct grip points, no extra offset/rotation/freeze. Prefer explicit safe handle socket for swords; do not claim mesh recognition if evidence false. "
                 "For surrogate meshes, semantics are intended behavior, not actual geometry. "
                 "First frame=start; increasing integer frame <=end. frame means full contact reached. "
                 "blend (frames before contact) default 6. FLIGHT requires previous release and next catch state; no terminal FLIGHT. "
                 "HOVER optional fields distance,height,side (signed fractions of height), gain (0-4), turns (-20..20), spin_axis X/Y/Z. "
                 "FLIGHT optional arc (height fraction), turns, spin_axis. WORLD means prop's initial scene transform. "
                 "Observations are palm-mouth/pocket distances and palm speed normalized by body height, "
                 "body coordinates right/forward/up. Use actual observations, not arbitrary timing. "
                 "Do not invent perfect contacts if measured distances are large. Do not output code, bone or world transforms. "
                 "If requested motion contradicts existing body animation, state limitation in summary.")
            self._queue=queue.Queue();self._cancel=threading.Event()
            self._signature=planning_signature(p)
            def worker():
                try:
                    content,*_=call_chat_completion(cfg,[{"role":"system","content":sys},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}],cancel_event=self._cancel)
                    self._queue.put((True,extract_json_from_text(content)))
                except Exception as e:self._queue.put((False,str(e)))
            self._timer=context.window_manager.event_timer_add(.2,window=context.window)
            context.window_manager.modal_handler_add(self)
            threading.Thread(target=worker,daemon=True).start()
            p.status="AI 正在规划阶段（Esc 取消；不上传视频或网格）"
            return {"RUNNING_MODAL"}
        except Exception as e:return err(self,p,e)
    def finish(self,context):
        if self._timer:
            context.window_manager.event_timer_remove(self._timer);self._timer=None
    def modal(self,context,event):
        p=context.scene.ai_prop_studio
        if event.type=="ESC":
            self._cancel.set();self.finish(context);p.status="已取消 AI 计划";return {"CANCELLED"}
        if event.type!="TIMER":return {"PASS_THROUGH"}
        try:ok,result=self._queue.get_nowait()
        except queue.Empty:return {"PASS_THROUGH"}
        self.finish(context)
        try:
            signature=planning_signature(p)
            if signature!=self._signature:raise ValueError("规划期间对象、描述或范围已改变，请重新生成")
            if not ok:raise ValueError(result)
            write_plan(p,validate(result,p.start,p.end,p.hand))
            self.report({"INFO"},"AI 阶段计划已生成，请检查后烘焙")
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)
    def cancel(self,context):
        if hasattr(self,"_cancel"):self._cancel.set()
        self.finish(context)

class AIPROP_OT_text(bpy.types.Operator):
    bl_idname="ai_prop.open_plan";bl_label="将计划导出到 Text Editor"
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            plan=checked_plan(p)
            t=p.plan_text or bpy.data.texts.new("AI Prop Motion Plan.json")
            t.clear();t.write(json.dumps(plan,ensure_ascii=False,indent=2));p.plan_text=t
            p.status="已创建文本块；在 Text Editor 编辑，再点击“读取文本计划”"
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)

class AIPROP_OT_read(bpy.types.Operator):
    bl_idname="ai_prop.read_plan";bl_label="读取文本计划"
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            if not p.plan_text:raise ValueError("请选择计划 Text 数据块")
            a,b=frame_range(p);write_plan(p,validate(json.loads(p.plan_text.as_string()),a,b,p.hand))
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)

class AIPROP_OT_calibrate(bpy.types.Operator):
    bl_idname="ai_prop.capture_calibration";bl_label="记录当前道具姿态";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            obj=check_prop(p);rig=get_rig(p);placed=obj.matrix_world.copy()
            s=snapshots(context,p,rig,[context.scene.frame_current])[0]
            state=p.calibrate_state
            if state=="HOVER":
                ph={"gain":1.,"distance":p.distance,"height":p.height,"side":0.}
                anchor=hover_anchor(p,s,ph,rig.height)
            else:
                if state not in s["anchors"]:raise ValueError("请先选择该场景目标")
                anchor=s["anchors"][state]
            m=anchor.inverted_safe()@placed
            d=cal_data(obj);d[cal_key(p,state)]=[float(x) for row in m for x in row]
            obj[CALKEY]=json.dumps(d);p.status="已记录 "+state+" 校准（含尺寸）"
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)

class AIPROP_OT_clear_cal(bpy.types.Operator):
    bl_idname="ai_prop.clear_calibration";bl_label="清除当前状态校准";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            obj=check_prop(p);get_rig(p);d=cal_data(obj);d.pop(cal_key(p,p.calibrate_state),None)
            if not p.role_text.strip() and not p.placeholder:d.pop(p.actor.name+"|"+p.hand+"|"+p.calibrate_state,None)
            obj[CALKEY]=json.dumps(d);p.status="已清除当前状态校准";return {"FINISHED"}
        except Exception as e:return err(self,p,e)

class AIPROP_OT_remove_ik(bpy.types.Operator):
    bl_idname="ai_prop.remove_ik";bl_label="移除本插件手腕修正";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            get_rig(p);delete_ik(p.actor);p.status="已移除本插件的 IK 与辅助目标；原动作保留"
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)

class AIPROP_OT_bake(bpy.types.Operator):
    bl_idname="ai_prop.bake_motion";bl_label="烘焙道具动作（独立 Action）";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio;scene=context.scene;old=scene.frame_current;sub=scene.frame_subframe
        try:
            obj=check_prop(p,True);rig=get_rig(p);a,b=frame_range(p);plan=checked_plan(p)
            if managed_constraints(p.actor):raise ValueError("请先移除上一次本插件的手腕 IK 修正，再重新烘焙")
            if context.mode!="OBJECT":raise ValueError("请切换到物体模式再烘焙")
            world=obj.matrix_world.copy()
            data=snapshots(context,p,rig,range(a,b+1))
            if "dribble" in plan:
                bake_dribble(context,p,rig,data,world,plan)
                self.report({"INFO"},p.status[:450])
                return {"FINISHED"}
            sol=Solver(p,data,rig,plan,world);rows=sol.evaluate()
            # Warn about rotations too fast to represent reliably at one key per frame.
            for i,(f,m,w) in enumerate(rows):
                if not all(math.isfinite(v) for rr in m for v in rr):raise ValueError("求解得到无效矩阵")
            warn=[]
            for i,ph in enumerate(plan["phases"]):
                if ph["state"] in ("HOVER","FLIGHT"):
                    stop=plan["phases"][i+1]["frame"] if i+1<len(plan["phases"]) else b
                    if abs(ph["turns"])*360/max(1,stop-ph["frame"])>=170:
                        raise ValueError("旋转每帧过快，可能出现方向混叠；请减少圈数或增加帧数")
            # Preflight IK so a conflicting rig does not prevent successful prop bake.
            action=key_transforms(obj,rows,"AI Prop | "+obj.name+" | "+str(a)+"-"+str(b))
            if p.use_ik:
                try:warn.append(install_ik(context,p,rig,sol,rows))
                except Exception as e:warn.append("道具已成功，IK 未启用："+str(e))
            # Report source contact error (does not claim post-IK exactness).
            max_m=0.;mouth_rows=0
            local=grip_point(sol.g,p.hand)
            if sol.cal[p.hand] is not None:local=sol.cal[p.hand].inverted_safe().translation
            for f,m,w in rows:
                if w>.99:
                    mouth_rows+=1
                    max_m=max(max_m,(m@local-sol.sample(f)["hands"][p.hand]["palm"]).length/rig.height)
            if mouth_rows:warn.append("原动捕嘴部阶段主手最大偏差 %.1f%% 身高"% (100*max_m))
            if sol.dual_frames:warn.append("双手阶段次手最大偏差 %.1f%% 身高（主手优先，无拉伸）"%(100*sol.dual_error))
            if sol.g.kind=="SWORD" and not p.placeholder and sol.g.explicit & {"GRIP_R","GRIP_L"}:
                warn.append("已使用保存的剑柄接触点")
            elif sol.g.kind=="SWORD" and not p.placeholder and sol.g.evidence.get("ok"):
                warn.append("剑柄几何证据通过，护手宽度对比 %.2f 倍"%sol.g.evidence["contrast"])
            if p.placeholder:warn.append("替身模式：语义不等于真实模型形状")
            p.status=f"已烘焙 {len(rows)} 帧：{action.name}；"+ "；".join(warn)
            self.report({"INFO"},p.status[:450])
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)
        finally:
            scene.frame_set(old,subframe=sub)


class AIPROP_OT_restore(bpy.types.Operator):
    bl_idname="ai_prop.restore_action";bl_label="恢复道具上一个 Action";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            obj=check_prop(p,True);ad=obj.animation_data;current=ad.action if ad else None
            if not current or "_aiprop_previous_action" not in current:raise ValueError("当前道具没有本插件生成的可恢复 Action")
            name=current["_aiprop_previous_action"];old=bpy.data.actions.get(name) if name else None
            if name and old is None:raise ValueError("旧 Action 已被重命名或删除")
            mode=current.get("_aiprop_previous_rotation_mode","QUATERNION")
            slot=current.get("_aiprop_previous_slot","")
            current.use_fake_user=True
            ad.action=old
            if old and slot and hasattr(ad,"action_slot"):
                for candidate in old.slots:
                    if candidate.identifier==slot:ad.action_slot=candidate;break
            obj.rotation_mode=mode
            if p.actor and any(getattr(c,"target",None) and c.target.get("_aiprop_prop")==obj.name for _,c in managed_constraints(p.actor)):delete_ik(p.actor)
            if not old:
                raw=current.get("_aiprop_previous_matrix")
                if raw is not None and len(raw)==16:obj.matrix_world=Matrix([raw[i:i+4] for i in range(0,16,4)])
            context.scene.frame_set(context.scene.frame_current,subframe=context.scene.frame_subframe)
            p.status="已恢复道具旧 Action（新 Action 仍保存在工程中）" if old else "已解除当前 Action 并恢复原始变换"
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)


def preview_markers(p):
    return [o for o in p.prop.children if o.get("_aiprop_preview_socket")] if p.prop else []
def marker_for(p,role):
    return next((o for o in preview_markers(p) if o.get("_aiprop_socket")==role and o.get("_aiprop_role")==role_key(p)),None)
def save_socket(p,role,point):
    db=socket_store(p);profile=db.setdefault(role_key(p),{})
    profile[role]=[float(v) for v in point]
    p.prop[SOCKET_KEY]=json.dumps(db,ensure_ascii=False)
def display_socket(p,context,role,point,basis,size):
    o=marker_for(p,role)
    if o is None:
        o=bpy.data.objects.new("AI Socket | "+role,None)
        context.collection.objects.link(o)
        o.parent=p.prop
        o.matrix_parent_inverse=Matrix.Identity(4)
        o["_aiprop_preview_socket"]=True
        o["_aiprop_socket"]=role;o["_aiprop_role"]=role_key(p)
        o.hide_render=True;o.show_in_front=True;o.show_name=True
        o.empty_display_type="SPHERE" if role.startswith("GRIP") else "PLAIN_AXES"
        o.color=(.1,.8,.3,1.) if role.startswith("GRIP") else (.95,.55,.1,1.)
    m=basis.to_4x4();m.translation=point
    o.matrix_basis=m;o.empty_display_size=size
    o.hide_set(False)
    return o
class AIPROP_OT_preview_sockets(bpy.types.Operator):
    bl_idname="ai_prop.preview_sockets";bl_label="预览 / 刷新道具接触点";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            check_prop(p);r=get_rig(p);g=geometry(p,r.height,chosen_kind(p))
            for o in preview_markers(p):o.hide_set(True)
            # Display size uses unscaled local bounding extent; inherited scale follows the prop.
            points=mesh_points(p.prop)
            span=float(np.linalg.norm(np.ptp(points,axis=0))) if points is not None else 1.
            roles=("GRIP_R","GRIP_L","USE","BASE","CENTER","CUSTOM_A","CUSTOM_B")
            for role in roles:
                if role.startswith("CUSTOM") and role not in g.explicit and role!=p.socket_role:continue
                display_socket(p,context,role,g.points[role],g.basis,max(1e-5,span*.022))
            if g.kind=="SWORD" and not p.placeholder and g.explicit & {"GRIP_R","GRIP_L"}:
                p.socket_info="已使用保存的剑柄接触点覆盖自动建议。请核对绿标。"
            elif g.kind=="SWORD" and not p.placeholder:
                p.socket_info=("检测到护手证据，抓握位置在柄端 %.1f%%，护手宽度对比 %.2f 倍；请查看绿标。"%(100*g.evidence.get("grip_fraction",0),g.evidence.get("contrast",0))) if g.evidence.get("ok") else "未检测到可靠剑柄结构。预览仅供参考；请移动 GRIP_R 或 GRIP_L 并保存。"
            elif p.placeholder:p.socket_info="替身模式：接触点为替身模型上的几何建议，不代表真实道具的结构。"
            else:p.socket_info="已预览 "+g.kind+" 接触点。几何建议需核对，尤其是杯把、按钮、吹口。"
            self.report({"INFO"},p.socket_info);return {"FINISHED"}
        except Exception as e:return err(self,p,e)
class AIPROP_OT_save_socket(bpy.types.Operator):
    bl_idname="ai_prop.save_socket";bl_label="保存预览标记位置为接触点";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            check_prop(p);o=marker_for(p,p.socket_role)
            if o is None:raise ValueError("请先生成接触点预览")
            point=p.prop.matrix_world.inverted_safe()@o.matrix_world.translation
            save_socket(p,p.socket_role,point)
            p.socket_info="已保存 "+p.socket_role+" 的模型局部坐标；同一模型与语义可重复使用。"
            self.report({"INFO"},p.socket_info);return {"FINISHED"}
        except Exception as e:return err(self,p,e)
class AIPROP_OT_cursor_socket(bpy.types.Operator):
    bl_idname="ai_prop.cursor_socket";bl_label="用 3D 光标保存接触点";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            check_prop(p)
            point=p.prop.matrix_world.inverted_safe()@context.scene.cursor.location
            save_socket(p,p.socket_role,point)
            o=marker_for(p,p.socket_role)
            if o is not None:o.location=point
            p.socket_info="已从 3D 光标记录 "+p.socket_role+"，保存为模型局部坐标。"
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)
class AIPROP_OT_reset_socket(bpy.types.Operator):
    bl_idname="ai_prop.reset_socket";bl_label="清除该接触点的手动覆盖";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            check_prop(p);db=socket_store(p);db.get(role_key(p),{}).pop(p.socket_role,None)
            p.prop[SOCKET_KEY]=json.dumps(db,ensure_ascii=False)
            o=marker_for(p,p.socket_role)
            if o is not None:o.hide_set(True)
            p.socket_info="已清除 "+p.socket_role+" 覆盖；下次预览重新计算。"
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)
class AIPROP_OT_hide_sockets(bpy.types.Operator):
    bl_idname="ai_prop.hide_sockets";bl_label="隐藏接触点预览";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        for o in preview_markers(context.scene.ai_prop_studio):o.hide_set(True)
        return {"FINISHED"}

class AIPROP_OT_body_anchor(bpy.types.Operator):
    bl_idname="ai_prop.make_body_anchor";bl_label="从 3D 光标创建随骨骼锚点";bl_options={"REGISTER","UNDO"}
    target:EnumProperty(items=[("MOUTH","嘴部","头骨随动"),("POCKET","口袋 / 体侧","髋骨随动"),("TARGET_A","自定义目标 A","选定骨骼随动"),("TARGET_B","自定义目标 B","选定骨骼随动")])
    def execute(self,context):
        p=context.scene.ai_prop_studio
        try:
            r=get_rig(p);arm=p.actor
            if self.target=="MOUTH":slot="head";bone=r.bones[slot]
            elif self.target=="POCKET":slot="hips";bone=r.bones[slot]
            else:
                bone=p.anchor_bone.strip()
                if bone not in arm.pose.bones:raise ValueError("自定义锚点需要填写正确的骨骼名称")
            sc=context.scene
            # Bone parenting preserves a cursor-aligned world matrix, then follows animation.
            o=bpy.data.objects.new("AI Anchor | "+self.target,None)
            context.collection.objects.link(o);o.empty_display_type="PLAIN_AXES"
            o.empty_display_size=max(.0001,r.height*.025);o.show_in_front=True;o.show_name=True;o.hide_render=True
            o.parent=arm;o.parent_type="BONE";o.parent_bone=bone
            context.view_layer.update()
            o.matrix_world=sc.cursor.matrix.copy()
            context.view_layer.update()
            setattr(p,{"MOUTH":"mouth_target","POCKET":"pocket_target","TARGET_A":"target_a","TARGET_B":"target_b"}[self.target],o)
            p.status="已创建 "+self.target+" 骨骼锚点：可调整其位置与旋转。"
            return {"FINISHED"}
        except Exception as e:return err(self,p,e)

class VIEW3D_PT_ai_prop_studio(bpy.types.Panel):
    bl_label="通用道具交互 · Universal Prop Studio"
    bl_idname="VIEW3D_PT_ai_prop_studio"
    bl_space_type="VIEW_3D";bl_region_type="UI";bl_category="AI 动画"
    def draw(self,context):
        p=context.scene.ai_prop_studio;lay=self.layout
        box=lay.box();box.label(text="① 绑定已动捕的角色与道具",icon="ARMATURE_DATA")
        box.operator("ai_prop.bind_selection",icon="RESTRICT_SELECT_OFF")
        box.prop(p,"actor");box.prop(p,"prop");box.prop(p,"hand")
        row=box.row(align=True);row.prop(p,"start");row.prop(p,"end")
        box.operator("ai_prop.sync_range",icon="TIME")
        box=lay.box();box.label(text="② 描述道具行为 / 接触阶段",icon="SCRIPT")
        box.prop(p,"role_text");box.prop(p,"placeholder")
        box.prop(p,"prompt");box.prop(p,"mode");box.prop(p,"kind")
        box.prop(p,"auto_scale")
        if p.auto_scale:box.prop(p,"size_ratio")
        box.prop(p,"blend")
        box.prop(p,"target_a");box.prop(p,"target_b")
        if p.mode in {"AUTO","HOVER","THROW"}:
            row=box.row(align=True);row.prop(p,"distance");row.prop(p,"height");box.prop(p,"turns");box.prop(p,"hover_smooth")
        if p.mode=="DRIBBLE" or (p.prop and p.mode=="AUTO" and chosen_kind(p)=="BALL"):
            ball=box.box();ball.label(text="运球 / 反弹约束（默认自动）")
            ball.prop(p,"dribble_auto_hand")
            ball.prop(p,"dribble_floor_mode")
            if p.dribble_floor_mode=="Z":ball.prop(p,"dribble_ground_z")
            if p.dribble_floor_mode=="OBJECT":ball.prop(p,"dribble_ground_obj")
            ball.prop(p,"dribble_amplitude");ball.prop(p,"dribble_palm_depth")
        box.operator("ai_prop.local_plan",icon="KEY_HLT")
        row=box.row();row.operator_context="INVOKE_DEFAULT";row.operator("ai_prop.ai_plan",icon="LIGHT")
        if p.plan_json:
            try:
                plan=json.loads(p.plan_json)
                if "dribble" in plan:
                    dr=plan["dribble"];cs=dr["cycles"]
                    box.label(text=("右手" if dr["hand"]=="RIGHT_HAND" else "左手")+" / "+str(len(cs))+" 次")
                    box.label(text="释放 → 触地 → 接回（帧）")
                    for c in cs[:12]:box.label(text=f'{c["release"]} → {c["bounce"]} → {c["catch"]}')
                    if len(cs)>12:box.label(text="其余周期请在 Text Editor 查看")
                for ph in ([] if "dribble" in plan else plan.get("phases",[])[:14]):
                    row=box.row();row.label(text=str(ph["frame"])+"  "+ph["state"]+" / "+ph.get("socket","AUTO")+" / "+str(ph.get("blend",0))+"f")
                if len(plan.get("phases",[]))>14:box.label(text="其余阶段请在 Text Editor 查看")
            except Exception:box.label(text="计划格式错误",icon="ERROR")
            box.operator("ai_prop.open_plan",icon="TEXT")
        row=box.row(align=True);row.prop(p,"plan_text",text="");row.operator("ai_prop.read_plan",text="读取")
        box=lay.box();box.label(text="③ 道具接触点 / 几何识别",icon="EMPTY_AXIS")
        box.operator("ai_prop.preview_sockets",icon="VIEWZOOM")
        box.prop(p,"socket_role")
        box.operator("ai_prop.save_socket",icon="KEY_HLT")
        box.operator("ai_prop.cursor_socket",icon="CURSOR")
        row=box.row(align=True);row.operator("ai_prop.reset_socket",text="清除选中覆盖");row.operator("ai_prop.hide_sockets",text="隐藏预览")
        import textwrap
        for line in textwrap.wrap(p.socket_info,width=28)[:6]:box.label(text=line)
        box=lay.box();box.prop(p,"advanced",toggle=True)
        if p.advanced:
            box.label(text="锚点均为角色身高比例")
            box.prop(p,"mouth_target");box.prop(p,"pocket_target")
            row=box.row(align=True);row.operator("ai_prop.make_body_anchor",text="光标→嘴部").target="MOUTH";row.operator("ai_prop.make_body_anchor",text="光标→口袋").target="POCKET"
            box.prop(p,"anchor_bone")
            row=box.row(align=True);row.operator("ai_prop.make_body_anchor",text="骨骼→目标 A").target="TARGET_A";row.operator("ai_prop.make_body_anchor",text="骨骼→目标 B").target="TARGET_B"
            box.prop(p,"ear_side");box.prop(p,"ear_up")
            for k in ("mouth_forward","mouth_up","pocket_side","pocket_forward","pocket_up","palm_ratio","palm_offset"):box.prop(p,k)
            box.label(text="将道具摆到当前接触姿态后记录",icon="EMPTY_AXIS")
            box.prop(p,"calibrate_state");box.operator("ai_prop.capture_calibration")
            if p.prop and p.actor and cal_matrix(p,p.calibrate_state) is not None:
                box.label(text="当前状态已有校准",icon="CHECKMARK")
            box.operator("ai_prop.clear_calibration")
            box.prop(p,"use_ik");box.operator("ai_prop.remove_ik")
        box=lay.box();box.label(text="④ 生成独立道具 Action",icon="ACTION")
        row=box.row();row.scale_y=1.4;row.enabled=bool(p.plan_json and p.prop and p.actor)
        row.operator("ai_prop.bake_motion",icon="PLAY")
        box.operator("ai_prop.restore_action",icon="LOOP_BACK")
        import textwrap
        for line in textwrap.wrap(p.status,width=28)[:10]:lay.label(text=line)

CLASSES=(AIPropSettings,AIPROP_OT_select,AIPROP_OT_range,AIPROP_OT_plan,AIPROP_OT_ai,
         AIPROP_OT_text,AIPROP_OT_read,AIPROP_OT_calibrate,AIPROP_OT_clear_cal,AIPROP_OT_remove_ik,
         AIPROP_OT_bake,AIPROP_OT_restore,AIPROP_OT_preview_sockets,AIPROP_OT_save_socket,AIPROP_OT_cursor_socket,
         AIPROP_OT_reset_socket,AIPROP_OT_hide_sockets,AIPROP_OT_body_anchor,VIEW3D_PT_ai_prop_studio)
def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.Scene.ai_prop_studio=PointerProperty(type=AIPropSettings)
def unregister():
    if hasattr(bpy.types.Scene,"ai_prop_studio"):del bpy.types.Scene.ai_prop_studio
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)

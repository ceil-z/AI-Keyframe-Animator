"""Conservative seam-only floor correction and planted-foot locking."""
import math
from mathutils import Vector
from .stitch_dynamics import smooth

def _rotation(pb):
    return pb.matrix_basis.to_quaternion().normalized()

def _set_rotation(pb, q, ref):
    q=q.normalized()
    if pb.rotation_mode=="QUATERNION":
        q.make_compatible(ref)
        pb.rotation_quaternion=q
    elif pb.rotation_mode=="AXIS_ANGLE":
        axis,a=q.to_axis_angle()
        pb.rotation_axis_angle=(a,axis.x,axis.y,axis.z)
    else:
        pb.rotation_euler=q.to_euler(pb.rotation_mode,pb.rotation_euler)

def _key(pb,f):
    path={"QUATERNION":"rotation_quaternion","AXIS_ANGLE":"rotation_axis_angle"}.get(pb.rotation_mode,"rotation_euler")
    pb.keyframe_insert(data_path=path,frame=f)

def _rotate_pose(context,pb,delta):
    # Pose-space rotation around the joint head; keep scale and translation.
    old_loc=pb.location.copy();old_scale=pb.scale.copy();ref=_rotation(pb)
    mat=delta.to_matrix().to_4x4() @ pb.matrix
    mat.translation=pb.head
    pb.matrix=mat
    q=_rotation(pb)
    pb.location=old_loc;pb.scale=old_scale
    _set_rotation(pb,q,ref)
    context.view_layer.update()

def _solve(context,chain,goal):
    thigh,shin,foot=chain
    a,b,c=thigh.head.copy(),shin.head.copy(),foot.head.copy()
    l1,l2=(b-a).length,(c-b).length
    d=goal-a
    if min(l1,l2,d.length)<1e-6:return False
    axis=d.normalized()
    dist=max(abs(l1-l2)+1e-5,min(l1+l2-1e-5,d.length))
    bend=b-a-axis*(b-a).dot(axis)
    if bend.length<1e-6:return False
    x=(l1*l1-l2*l2+dist*dist)/(2*dist)
    y=math.sqrt(max(0.0,l1*l1-x*x))
    knee=a+axis*x+bend.normalized()*y
    ankle=a+axis*dist
    foot_rot=foot.matrix.to_quaternion()
    saved=[_rotation(pb) for pb in chain]
    try:
        _rotate_pose(context,thigh,(b-a).rotation_difference(knee-a))
        _rotate_pose(context,shin,(foot.head-shin.head).rotation_difference(ankle-shin.head))
        _rotate_pose(context,foot,foot_rot@foot.matrix.to_quaternion().inverted())
        if (foot.head-goal).length>(c-goal).length+1e-5:
            raise ValueError("Unreachable planted-foot target")
        return True
    except Exception:
        for pb,q in zip(chain,saved):_set_rotation(pb,q,q)
        context.view_layer.update()
        return False

def polish_contacts(context,arm,hips_name,floor,scale,start,total,intervals,normalize,is_smplh,ground,lock,report):
    scene=context.scene
    fps=scene.render.fps/max(1e-6,scene.render.fps_base)
    world=arm.matrix_world.copy(); inv=world.inverted_safe()
    bones={}
    for pb in arm.pose.bones:
        bones.setdefault(normalize(pb.name,is_smplh=is_smplh),pb)
    # No persistent constraints or auxiliary scene objects are created.
    legs={}
    for side in ("left","right"):
        t,s,f=[bones.get(side+k) for k in ("upleg","leg","foot")]
        toe=bones.get(side+"toebase")
        if t and s and f and s.parent==t and f.parent==s:
            if not any(pb.constraints for pb in (t,s,f)):
                legs[side]=((t,s,f),toe)
    feet=[pb for key,pb in bones.items() if key in {"leftfoot","rightfoot","lefttoebase","righttoebase"}]
    if not feet:
        report.warnings.append("未识别脚骨，跳过接缝贴地/锁脚")
        return
    if lock and not legs:
        report.warnings.append("未找到直接相连且无约束的腿链，跳过锁脚")
    hips=arm.pose.bones[hips_name]
    loc_inv=(world@hips.bone.matrix_local).to_3x3().inverted_safe()
    from .compat import get_fcurves_for_id
    for fc in get_fcurves_for_id(arm):fc.update()
    count=0
    # Windows are independent. Only keys within each transition are touched.
    for begin,end,bridge in intervals:
        begin=max(0,begin);end=min(total-1,end)
        if end<begin:continue
        pad=max(2,round(fps/15))
        lo=max(0,begin-pad);hi=min(total-1,end+pad)
        samples={side:{} for side in legs};raw={};locations={}
        for i in range(lo,hi+1):
            scene.frame_set(start+i);context.view_layer.update()
            locations[i]=hips.location.copy()
            z=min(min((world@pb.head).z,(world@pb.tail).z) for pb in feet)
            raw[i]=max(0.0,floor-z)
            for side,(chain,toe) in legs.items():
                foot=chain[2]
                anchor=world@(toe.head if toe else foot.head)
                low=min((world@foot.head).z,(world@foot.tail).z)
                if toe:low=min(low,(world@toe.head).z,(world@toe.tail).z)
                samples[side][i]=(anchor.copy(),low)
        def envelope(i):
            if end-begin<2:return 0.0 if bridge else 0.5
            ramp=max(1,min(pad,(end-begin)//2))
            # Source frames surrounding a bridge stay untouched, and
            # both ends of every correction taper to zero.
            return smooth(min(1.0,(i-begin+1)/(ramp+1),(end-i+1)/(ramp+1)))
        fixes={side:{} for side in legs}
        if lock:
            for side,seq in samples.items():
                # Use actual world foot velocity, local low height, and a
                # minimum contact duration; never lock a fast swinging foot.
                local_floor=min(v[1] for v in seq.values())
                low_limit=min(floor+scale*0.12,local_floor+scale*0.07)
                runs=[];run=[]
                for i in range(lo,hi+1):
                    a=max(lo,i-1);b=min(hi,i+1)
                    v=seq[b][0]-seq[a][0]
                    vel=v.length/max(1,b-a)*fps
                    active=seq[i][1]<=low_limit and vel<scale*1.15
                    if active:run.append(i)
                    elif run:runs.append(run);run=[]
                if run:runs.append(run)
                for run in runs:
                    if len(run)<max(2,round(fps*0.055)):continue
                    anchor=seq[run[0]][0]
                    for k,i in enumerate(run):
                        if begin<=i<=end:
                            delta=anchor-seq[i][0];delta.z=0.0
                            # Avoid overextending cartoon or unusually short legs.
                            limit=0.10*scale
                            if delta.length>limit:delta*=limit/delta.length
                            fade=smooth(min(1.0,(k+1)/2,(len(run)-k)/2))
                            fixes[side][i]=delta*fade*envelope(i)
        for i in range(begin,end+1):
            f=start+i;scene.frame_set(f);context.view_layer.update()
            if ground:
                # Smooth a local correction, not the original motion curve.
                dz=(raw.get(i-2,raw[i])+2*raw.get(i-1,raw[i])+3*raw[i]+2*raw.get(i+1,raw[i])+raw.get(i+2,raw[i]))/9
                dz=min(scale*0.20,max(raw[i]*0.65,dz))*envelope(i)
                if dz>1e-5:
                    hips.location=locations[i]+loc_inv@Vector((0,0,dz))
                    hips.keyframe_insert(data_path="location",frame=f)
                    context.view_layer.update()
            for side,(chain,toe) in legs.items():
                delta=fixes[side].get(i)
                if delta is None or delta.length<scale*0.001:continue
                ankle=world@chain[2].head
                if _solve(context,chain,inv@(ankle+delta)):
                    for pb in chain:_key(pb,f)
                    count+=1
    if count:
        report.warnings.append(f"接缝锁脚：{count} 次腿链修正")

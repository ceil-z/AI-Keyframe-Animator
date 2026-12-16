"""Phase-aware clip stitching, velocity-aware bridges and inertial offsets."""
import math
from mathutils import Quaternion, Vector

def smooth(u):
    u = max(0.0, min(1.0, u))
    return u*u*u*(10.0+u*(-15.0+6.0*u))

def logq(q):
    q = q.normalized()
    if q.w < 0.0:
        q.negate()
    v = Vector((q.x, q.y, q.z))
    n = v.length
    return v * (2.0*math.atan2(n, max(0.0, q.w))/n) if n > 1e-9 else v*2.0

def expq(v):
    n = v.length
    return Quaternion(v/n, n) if n > 1e-9 else Quaternion((1,0,0,0))

def slerp(a, b, u):
    b = b.copy()
    if a.dot(b) < 0:
        b.negate()
    return a.slerp(b, u).normalized()

def angle(a,b):
    return logq(a @ b.inverted()).length

def velocity(seq, i):
    # One-sided differences at clip boundaries; central differences inside.
    lo, hi = max(0,i-1), min(len(seq)-1,i+1)
    return (seq[hi]-seq[lo])/max(1,hi-lo)

def angular_velocity(seq,i):
    lo, hi = max(0,i-1), min(len(seq)-1,i+1)
    return logq(seq[hi] @ seq[lo].inverted())/max(1,hi-lo)

def direction(seq,i,window=4):
    lo,hi=max(0,i-window),min(len(seq)-1,i+window)
    d=seq[hi]-seq[lo]
    d.z=0.0
    return d/max(1,hi-lo)

def heading(q,forward):
    d=q@forward
    return math.atan2(d.y,d.x)

def wrap(a):
    return math.atan2(math.sin(a),math.cos(a))

def yaw_for(ap, ar, ai, bp, br, bi, forward, align):
    if not align:
        return Quaternion((1,0,0,0))
    a,b=direction(ap,ai),direction(bp,bi)
    # Travel heading avoids accumulating the normal left/right pelvic sway
    # on every repetition of a translating running clip.
    if min(a.length,b.length)>1e-5 and 0.3 < a.length/b.length < 3.3:
        d=wrap(math.atan2(a.y,a.x)-math.atan2(b.y,b.x))
        # Do not confuse backwards/lateral travel with character facing.
        facing=wrap(heading(ar[ai],forward)-heading(br[bi],forward))
        if abs(wrap(d-facing))>math.radians(50):
            d=facing
    else:
        d=wrap(heading(ar[ai],forward)-heading(br[bi],forward))
    return Quaternion((0,0,1),d)

def decay(x,v,u,duration):
    # Cubic Hermite: offset and slope at start; both zero at end.
    return x*(1-3*u*u+2*u*u*u) + v*(duration*(u-2*u*u+u*u*u))

def hermite(a,b,va,vb,u,duration):
    return a+(b-a)*(3*u*u-2*u*u*u)+va*(duration*(u-2*u*u+u*u*u))+vb*(duration*(-u*u+u*u*u))

def bridge_rotation(a,b,va,vb,u,duration):
    # Spherical cubic Bezier with tangent controls, bounded to avoid
    # multiple turns when bridging completely unrelated motions.
    def limited(v):
        return v*min(1.0,1.25/max(1e-9,v.length))
    c1=expq(limited(va*(duration/3))) @ a
    c2=expq(limited(-vb*(duration/3))) @ b
    ab=slerp(a,c1,u); bc=slerp(c1,c2,u); cd=slerp(c2,b,u)
    return slerp(slerp(ab,bc,u),slerp(bc,cd,u),u)

def weight(key):
    if key in {"leftupleg","rightupleg","leftleg","rightleg","leftfoot","rightfoot"}:
        return 3.0
    if key in {"lefttoebase","righttoebase"}:
        return 1.8
    if "hand" in key and key not in {"lefthand","righthand"}:
        return 0.10
    if key in {"leftarm","rightarm","leftforearm","rightforearm","spine","spine1","spine2"}:
        return 1.0
    return 0.35

def match_pair(ap,ar,ac,bp,br,bc,keys,forward,scale,search,align_yaw,
               tail_limit=None, overlap=0, fps=30.0, yaw_hint=None):
    """Search bounded trims; compare poses, angular velocities and root motion.
    Overlap mode compares the beginning AND end of the overlap.
    """
    n,m=len(ap),len(bp)
    at=min(search,max(0,n//3),max(0,n-2),n-2 if tail_limit is None else tail_limit)
    bt=min(search,max(0,m//3),max(0,m-2))
    names=[(bn,weight(keys.get(bn,""))) for bn in ac.keys() & bc.keys()
           if weight(keys.get(bn,""))>=0.35]
    # Compare local quaternion features, no world translation bias.
    feat_a={i:[(ac[bn][i],angular_velocity(ac[bn],i)) for bn,_ in names]
            for i in range(max(0,n-at-overlap-2),n)}
    feat_b={i:[(bc[bn][i],angular_velocity(bc[bn],i)) for bn,_ in names]
            for i in range(min(m,bt+overlap+2))}
    sw=max(1.0,sum(w for _,w in names))
    fps_scale=max(0.1,fps/30.0)
    def cost(i,j,yaw,advance):
        a,b=feat_a[i],feat_b[j]
        # For a hard cut, compare B to one-frame prediction of A, not A itself.
        pose=vel=0.0
        for (qa,va),(qb,vb),(_,w) in zip(a,b,names):
            pred=expq(va*advance) @ qa
            pose+=w*angle(pred,qb)**2
            vel+=w*((va-vb).length*fps_scale)**2
        va,vb=velocity(ap,i),yaw@velocity(bp,j)
        root_v=(va-vb).length*fps_scale/scale
        root_z=(ap[i].z+va.z*advance-bp[j].z)/scale
        root_rot=angle(expq(angular_velocity(ar,i)*advance)@ar[i],yaw@br[j])
        return pose/sw + 1.8*vel/sw + 2.0*root_v**2 + 2.0*root_z**2 + 0.25*root_rot**2
    best=(float("inf"),n-1,0)
    for trim_a in range(at+1):
        aend=n-1-trim_a
        for j in range(bt+1):
            if trim_a+j>search:continue
            if overlap:
                k=overlap
                if k<2 or aend+1<k or m-j-1<k:
                    continue
                i=aend-k+1
                yaw=yaw_hint if yaw_hint is not None else yaw_for(ap,ar,i,bp,br,j,forward,align_yaw)
                c=0.5*(cost(i,j,yaw,0)+cost(aend,j+k-1,yaw,0))
            else:
                yaw=yaw_hint if yaw_hint is not None else yaw_for(ap,ar,aend,bp,br,j,forward,align_yaw)
                c=cost(aend,j,yaw,1)
            # Small trim penalty: keep all material when already compatible.
            c+=0.008*(trim_a+j)
            if c<best[0]:
                best=(c,aend,j)
    return best

def straight_path(seq,scale):
    if len(seq)<8:return False
    net=seq[-1]-seq[0];net.z=0.0
    a=direction(seq,0,6);b=direction(seq,len(seq)-1,6)
    if min(a.length,b.length)<1e-6 or net.length<scale*0.2:return False
    length=sum(math.hypot((seq[i]-seq[i-1]).x,(seq[i]-seq[i-1]).y) for i in range(1,len(seq)))
    alignment=(a.x*b.x+a.y*b.y)/(a.length*b.length)
    return alignment>math.cos(math.radians(15)) and net.length>0.96*max(length,1e-6)

def assemble(sampled_list,bones,keys,forward,scale,anchor,report,fps,search_frames,adaptive):
    out_p=[];out_r=[];out_c={bn:[] for bn in bones}
    intervals=[]
    identity=Quaternion((1,0,0,0))
    last_start=0
    previous_sd=None;previous_yaw=identity
    for ci,(spec,sd) in enumerate(sampled_list):
        bp=sd.hips_world_pos; br=sd.hips_world_rot
        bc={bn:sd.joint_local_quats[bn] for bn in bones if bn in sd.joint_local_quats}
        # A missing channel holds its last known pose rather than snapping to rest.
        for bn in bones:
            if bn not in bc:
                q=out_c[bn][-1] if out_c[bn] else identity
                bc[bn]=[q]*len(bp)
        same_source=(previous_sd is sd or (previous_sd is not None and
            bool(getattr(sd,"filepath",None)) and sd.filepath==getattr(previous_sd,"filepath",None)))
        yaw_hint=previous_yaw if ci and same_source and spec.align_yaw and straight_path(bp,scale) else None
        mode=spec.blend_mode if spec.blend_mode in {"SMART","CROSSFADE","BRIDGE"} else "SMART"
        requested=max(0,int(spec.blend_frames))
        head=0
        n=len(out_p)
        blend=0
        cost=0.0
        if mode=="CROSSFADE" and adaptive and requested>0:
            requested=min(requested,max(3,round(8*fps/30)))
        # Restrict tail trimming to the most recent segment, never an older seam.
        if ci and requested>0 and mode in {"SMART","CROSSFADE"}:
            ov=min(requested,max(0,n-last_start-1),len(bp)-1) if mode=="CROSSFADE" else 0
            if ov==1:ov=0
            cost,end,head=match_pair(out_p,out_r,out_c,bp,br,bc,keys,forward,
                scale,search_frames,spec.align_yaw,max(0,n-last_start-max(2,ov+1)),ov,fps,yaw_hint)
            removed=n-end-1
            if removed:
                del out_p[end+1:];del out_r[end+1:]
                for seq in out_c.values():del seq[end+1:]
            if removed or head:
                report.warnings.append(f"{sd.name}: 自动匹配裁前段尾 {removed} 帧、后段头 {head} 帧")
            if cost>0.25:
                report.warnings.append(f"{sd.name}: 衔接差异较大，建议加入专门过渡动作")
        bp=bp[head:];br=br[head:];bc={bn:seq[head:] for bn,seq in bc.items()}
        n=len(out_p);m=len(bp)
        if not ci:
            yaw=identity
            offset=Vector((anchor[0]-bp[0].x,anchor[1]-bp[0].y,0))
        else:
            if mode=="CROSSFADE":
                blend=min(requested,max(0,n-last_start-1),m-1)
                if blend<2:blend=0
            ref=n-blend if blend else n-1
            yaw=yaw_hint if yaw_hint is not None else yaw_for(out_p,out_r,ref,bp,br,0,forward,spec.align_yaw)
            first=yaw@Vector((bp[0].x,bp[0].y,0))
            if spec.align_position:
                target=out_p[ref].copy()
                if not blend:
                    va=out_p[-1]-out_p[-2]
                    vb=yaw@(bp[1]-bp[0])
                    step=(va+vb)*0.5
                    # Bridge contains inserted frames, so its endpoint must
                    # advance by the complete gap, not remain stationary.
                    target+=step*(requested+1 if mode=="BRIDGE" else 1)
                offset=Vector((target.x-first.x,target.y-first.y,0))
            else:
                offset=Vector((anchor[0],anchor[1],0))
        p=[yaw@Vector((v.x,v.y,0))+offset+Vector((0,0,v.z)) for v in bp]
        r=[(yaw@q).normalized() for q in br]
        if ci and mode=="BRIDGE" and requested:
            duration=requested+1
            p0=out_p[-1];r0=out_r[-1]
            va=out_p[-1]-out_p[-2];vb=p[1]-p[0]
            wa=logq(out_r[-1]@out_r[-2].inverted());wb=logq(r[1]@r[0].inverted())
            c0={bn:out_c[bn][-1] for bn in bones}
            ca={bn:logq(out_c[bn][-1]@out_c[bn][-2].inverted()) for bn in bones}
            cb={bn:logq(bc[bn][1]@bc[bn][0].inverted()) for bn in bones}
            for k in range(1,duration):
                u=k/duration
                out_p.append(hermite(p0,p[0],va,vb,u,duration))
                out_r.append(bridge_rotation(r0,r[0],wa,wb,u,duration))
                for bn in bones:
                    out_c[bn].append(bridge_rotation(c0[bn],bc[bn][0],ca[bn],cb[bn],u,duration))
            intervals.append((n,n+requested-1,True))
            report.seam_frames.append(report.frame_start+n+requested//2)
            last_start=len(out_p)
        elif ci and mode=="CROSSFADE" and blend:
            start=n-blend
            for k in range(blend):
                w=smooth(k/max(1,blend-1))
                i=start+k
                out_p[i]=out_p[i].lerp(p[k],w)
                out_r[i]=slerp(out_r[i],r[k],w)
                for bn in bones:out_c[bn][i]=slerp(out_c[bn][i],bc[bn][k],w)
            report.seam_frames.append(report.frame_start+start+blend//2)
            intervals.append((start,n-1,False))
            p=p[blend:];r=r[blend:];bc={bn:seq[blend:] for bn,seq in bc.items()}
            last_start=n
        elif ci and mode=="SMART" and requested:
            # Predict a one-frame continuation, then decay the remaining pose
            # and velocity error on TOP of the new clip, never average cycles.
            duration=min(requested,m-1)
            if adaptive:
                duration=min(duration,max(3,round((4+min(1.0,math.sqrt(max(0,cost)))*10)*fps/30)))
            va=out_p[-1]-out_p[-2];vb=p[1]-p[0]
            dx=out_p[-1]+va-p[0];dv=va-vb
            if not spec.align_position:
                dx.x=dx.y=dv.x=dv.y=0.0
            wa=logq(out_r[-1]@out_r[-2].inverted());wb=logq(r[1]@r[0].inverted())
            dr=logq((expq(wa)@out_r[-1])@r[0].inverted())
            dw=wa-(expq(dr)@wb)
            if not spec.align_yaw:
                # Keep intentionally unaligned headings; still smooth tilt.
                dr.z=dw.z=0.0
            corr={}
            for bn in bones:
                a=out_c[bn];b=bc[bn]
                v=logq(a[-1]@a[-2].inverted());w=logq(b[1]@b[0].inverted())
                d=logq((expq(v)@a[-1])@b[0].inverted())
                corr[bn]=(d,v-(expq(d)@w))
            for k in range(duration):
                u=k/max(1,duration)
                p[k]+=decay(dx,dv,u,duration)
                r[k]=(expq(decay(dr,dw,u,duration))@r[k]).normalized()
                for bn,(d,v) in corr.items():
                    bc[bn][k]=(expq(decay(d,v,u,duration))@bc[bn][k]).normalized()
            intervals.append((max(0,n-1),n+duration-1,False))
            report.seam_frames.append(report.frame_start+n)
            last_start=n+duration
        else:
            if ci:report.seam_frames.append(report.frame_start+n)
            last_start=n
        out_p.extend(p);out_r.extend(r)
        for bn in bones:out_c[bn].extend(bc[bn])
        previous_sd=sd;previous_yaw=yaw
        report.clips_stitched+=1
    return out_p,out_r,out_c,intervals

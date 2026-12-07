"""Frame-synchronized dribble solver. Pure Python, no external APIs.
Heuristic contact inference, not a video ball tracker or rigid-body simulation.
"""
import math

def smooth_series(a,r):
    if r<=0:return list(a)
    return [sum(a[min(len(a)-1,max(0,i+k))]*(r+1-abs(k)) for k in range(-r,r+1))/(r+1)**2 for i in range(len(a))]

def extrema(a,delta):
    """Hysteresis turning points; ignores small jitters and merges shallow extrema."""
    if len(a)<3:return []
    lo=hi=0; trend=0; out=[]
    for i in range(1,len(a)):
        if trend==0:
            if a[i]<a[lo]:lo=i
            if a[i]>a[hi]:hi=i
            if a[i]-a[lo]>=delta:
                out.append((lo,"LOW"));trend=1;hi=i
            elif a[hi]-a[i]>=delta:
                out.append((hi,"HIGH"));trend=-1;lo=i
        elif trend==1:
            if a[i]>a[hi]:hi=i
            elif a[hi]-a[i]>=delta:
                out.append((hi,"HIGH"));trend=-1;lo=i
        else:
            if a[i]<a[lo]:lo=i
            elif a[i]-a[lo]>=delta:
                out.append((lo,"LOW"));trend=1;hi=i
    # Last partial swing is usable only if it has reached the amplitude gate.
    if trend==1 and (not out or hi>out[-1][0]) and a[hi]-a[lo]>=delta:out.append((hi,"HIGH"))
    if trend==-1 and (not out or lo>out[-1][0]) and a[hi]-a[lo]>=delta:out.append((lo,"LOW"))
    return out

def phase_gravity(a,b,t1,t2,g):
    # A single effective acceleration for both monotone segments.
    # Bound it to prevent a forced trajectory from turning before contact.
    return max(0.,min(g,1.96*a/max(t1*t1,1e-12),1.96*b/max(t2*t2,1e-12)))

def arc_height(f,release,bounce,catch,a,b,fps,g):
    """Ball bottom clearance. a/b are release/catch clearances in scene units."""
    t1=(bounce-release)/fps;t2=(catch-bounce)/fps
    ge=phase_gravity(a,b,t1,t2,g)
    if f<=bounce:
        t=(f-release)/fps
        v0=-a/t1+.5*ge*t1
        return max(0.,a+v0*t-.5*ge*t*t)
    t=(f-bounce)/fps
    v1=b/t2+.5*ge*t2
    return max(0.,v1*t-.5*ge*t*t)

def select_bounce(z,rel,catch,total_height,fps,g):
    """Choose floor time to match both ends and minimize hand/ball overlap."""
    a=z[rel]-total_height;b=z[catch]-total_height
    if min(a,b)<=.002:return None
    if catch-rel<2:return None
    ideal=rel+(catch-rel)*math.sqrt(a)/(math.sqrt(a)+math.sqrt(b))
    best=None
    for bounce in range(rel+1,catch):
        max_overlap=0.;mean_overlap=0.
        for f in range(rel+1,catch):
            top=arc_height(f,rel,bounce,catch,a,b,fps,g)+total_height
            err=max(0.,top-z[f])
            max_overlap=max(max_overlap,err);mean_overlap+=err
        # Keep bounce near the time ratio expected from travel distance.
        t1=(bounce-rel)/fps;t2=(catch-bounce)/fps
        ge=phase_gravity(a,b,t1,t2,g)
        vin=a/t1+.5*ge*t1;vout=b/t2+.5*ge*t2
        # Prefer a passive rebound, but prioritize the observed contact endpoints.
        cost=(4*max_overlap+mean_overlap/max(1,catch-rel)
              +.015*abs(bounce-ideal)/max(1,catch-rel)
              +.018*max(0.,vout/max(vin,1e-9)-1.)
              +.004*(1-ge/max(g,1e-9)))
        if best is None or cost<best[0]:
            best=(cost,bounce,max_overlap)
    return best

def infer_cycles(z,relative,fps,total_height,amplitude=.035,gravity=5.77):
    """z and relative z normalized by character height. total_height is proxy height/H."""
    n=len(z)
    if len(relative)!=n or not math.isfinite(fps) or fps<=0 or n<5:return [],0.
    zs=smooth_series(z,min(5,max(1,round(fps*.045))))
    rs=smooth_series(relative,min(5,max(1,round(fps*.045))))
    turns=extrema(zs,amplitude)
    found=[];quality=0.
    for (a,k),(v,l),(b,m) in zip(turns,turns[1:],turns[2:]):
        if (k,l,m)!=("HIGH","LOW","HIGH"):continue
        period=(b-a)/fps
        drop=min(zs[a]-zs[v],zs[b]-zs[v])
        if not .18<=period<=2.0 or drop<amplitude:continue
        if max(rs[a],rs[b])-rs[v]<amplitude*.45:continue # not just root bobbing
        if max(zs[a],zs[b])>1.12:continue # unlikely ordinary dribble above the head
        # Search nearby endpoints around the downward push and the upward receipt.
        # All indices are zero-based during inference.
        best=None
        for rel in sorted(set(max(a,min(v-1,round(a+(v-a)*t))) for t in (.18,.32,.48,.64))):
            for catch in sorted(set(min(b,max(v+1,round(v+(b-v)*t))) for t in (.36,.55,.74,.9))):
                if catch-rel<max(3,round(fps*.12)):continue
                if found and rel<=found[-1]["catch"]:continue
                cand=select_bounce(z,rel,catch,total_height,fps,gravity)
                if not cand:continue
                cost,bo,overlap=cand
                dur=(catch-rel)/fps
                # Prefer duration compatible with a bounce, but adapt to mocap timing.
                nominal=(math.sqrt(2*(z[rel]-total_height)/gravity)+math.sqrt(2*(z[catch]-total_height)/gravity))
                cost+=.018*abs(dur-nominal)/max(.2,nominal)
                cost+=.008*(abs(rel-(a+.32*(v-a)))+abs(catch-(v+.74*(b-v))))/max(1,b-a)
                if best is None or cost<best[0]:best=(cost,rel,bo,catch,overlap)
        if best:
            cost,rel,bo,catch,overlap=best
            # A large predicted hand overlap means this is not a credible dribble.
            if overlap>.075:continue
            found.append({"release":rel,"bounce":bo,"catch":catch})
            quality+=drop/(1+cost*10)
    return found,quality

def contact_text(cycles):
    return "；".join(f'{c["release"]}→{c["bounce"]}→{c["catch"]}' for c in cycles[:6])

def validate_dribble(raw,start,end):
    if not isinstance(raw,dict):raise ValueError("dribble 必须为对象")
    hand=raw.get("hand","RIGHT_HAND")
    if hand not in ("RIGHT_HAND","LEFT_HAND"):raise ValueError("运球手必须为 RIGHT_HAND 或 LEFT_HAND")
    cs=raw.get("cycles")
    if not isinstance(cs,list) or not 1<=len(cs)<=1000:raise ValueError("运球至少需要 1 个完整周期，最多 1000 个")
    out=[];last=start-1
    for c in cs:
        if not isinstance(c,dict):raise ValueError("运球周期必须为对象")
        times=[]
        for key in ("release","bounce","catch"):
            n=c.get(key)
            if isinstance(n,bool) or not isinstance(n,(int,float)) or not math.isfinite(n) or int(n)!=n:raise ValueError("运球接触帧必须为整数")
            times.append(int(n))
        r,b,k=times
        if not start<=r<b<k<=end or r<=last:raise ValueError("运球释放、触地、接回帧必须严格递增且不重叠")
        out.append(dict(release=r,bounce=b,catch=k));last=k
    return {"hand":hand,"cycles":out}

def trajectory(z,palm_xy,start,end,cycles,total_height,fps,gravity):
    """Output (x,y,bottom-clearance), plus diagnostics; exact endpoints and floor.
    z is palm height relative to floor, including user palm-surface offset.
    """
    if len(z)!=end-start+1 or len(palm_xy)!=len(z):raise ValueError("轨迹长度与帧范围不符")
    rows=[];i=0;overlap=0.;ground_clamped=0;accel=[];bounce_speeds=[]
    for c in cycles:
        r,b,k=(c[q] for q in ("release","bounce","catch"))
        a=z[r-start]-total_height;h=z[k-start]-total_height
        if min(a,h)<-1e-7:raise ValueError(f"第 {r}/{k} 帧手部过低：球无法在手与地面间容纳，请调整地面、手部偏移或球尺寸")
        if min(a,h)<=1e-8:raise ValueError(f"第 {r}/{k} 帧释放或接回高度不足")
        t1=(b-r)/fps;t2=(k-b)/fps
        ge=phase_gravity(a,h,t1,t2,gravity)
        accel.append(ge/gravity if gravity>0 else 0.)
        incoming=a/t1+.5*ge*t1
        outgoing=h/t2+.5*ge*t2
        bounce_speeds.append(outgoing/max(incoming,1e-9))
    for f in range(start,end+1):
        j=f-start
        while i<len(cycles) and f>cycles[i]["catch"]:i+=1
        c=cycles[i] if i<len(cycles) else None
        if c and c["release"]<=f<=c["catch"]:
            r,b,k=(c[q] for q in ("release","bounce","catch"))
            a=z[r-start]-total_height;h=z[k-start]-total_height
            t=(f-r)/(k-r)
            x=(1-t)*palm_xy[r-start][0]+t*palm_xy[k-start][0]
            y=(1-t)*palm_xy[r-start][1]+t*palm_xy[k-start][1]
            bottom=arc_height(f,r,b,k,a,h,fps,gravity)
            overlap=max(overlap,bottom+total_height-z[j])
        else:
            x,y=palm_xy[j];bottom=max(0.,z[j]-total_height)
            if z[j]<total_height:ground_clamped+=1
        rows.append((f,x,y,bottom))
    return rows,{"max_vertical_overlap":max(0.,overlap),"ground_clamped_frames":ground_clamped,
                 "min_gravity_ratio":min(accel,default=1.),
                 "max_bounce_speed_ratio":max(bounce_speeds,default=0.)}

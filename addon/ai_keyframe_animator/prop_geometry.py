"""Numerical rigid-prop geometry calibration, independent of Blender."""
import numpy as np
from .prop_planner import clamp

def estimate(pts,scale,kind,up_local):
    scaled=np.asarray(pts,dtype=float)*np.asarray(scale,dtype=float)
    c=scaled.mean(axis=0)
    _,axes=np.linalg.eigh(np.cov(scaled.T))
    x=axes[:,-1]
    if x[np.argmax(np.abs(x))]<0: x=-x
    # For sword, widest cross-section near guard determines which end is handle.
    if kind=="SWORD":
        y=axes[:,0]
        if y[np.argmax(np.abs(y))]<0: y=-y
        z=np.cross(x,y); z/=np.linalg.norm(z)
        t=(scaled-c)@x; w=(scaled-c)@z
        lo,hi=np.min(t),np.max(t); L=hi-lo
        widths=[]
        for j in range(20):
            mask=(t>=lo+j*L/20)&(t<=lo+(j+1)*L/20)
            widths.append(float(np.ptp(np.quantile(w[mask],[.02,.98]))) if mask.sum()>10 else 0)
        guard=(int(np.argmax(widths))+.5)/20
        if guard>.5:
            x=-x; z=-z;guard=1-guard
    else:
        # Harmonica: use imported object's vertical axis to choose top/bottom.
        up_local=np.asarray(up_local,dtype=float)
        z=max((axes[:,0],axes[:,1]),key=lambda a:abs(np.dot(a,up_local)))
        if np.dot(z,up_local)<0:z=-z
        y=np.cross(z,x); y/=np.linalg.norm(y)
        z=np.cross(x,y)
    B=np.column_stack((x,y,z))
    coords=scaled@B
    lo=coords.min(axis=0); hi=coords.max(axis=0); mid=(lo+hi)*.5
    L=float(hi[0]-lo[0])
    if L<1e-7: raise ValueError("道具网格尺寸异常")
    if kind=="SWORD":
        grip=mid.copy();grip[0]=lo[0]+L*clamp(guard-.105,.035,.32)
        gr=gl=grip; mouth=mid.copy()
    elif kind=="HARMONICA":
        gr=mid.copy();gr[0]+=L*.30
        gl=mid.copy();gl[0]-=L*.30
        mouth=mid.copy();mouth[1]=lo[1]
    else:
        gr=mid.copy();gl=mid.copy();mouth=mid.copy()
    return B,mid,gr,gl,mouth,L

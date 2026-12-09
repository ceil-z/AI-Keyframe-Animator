"""Run official MDM/DiP locally and convert 22 joint XYZ to approximate SMPL body rotations.
Executed by the external (trusted) Python interpreter, not Blender's Python.
No upstream code or weights bundled. Requires numpy and scipy in that environment.
"""
from __future__ import print_function
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

# Same coordinate basis/template used by the existing motion stitcher.
PARENTS=(-1,0,0,0,1,2,3,4,5,6,7,8,9,9,9,12,13,14,16,17,18,19)
REST=((-0.0018,-0.1908,0.0282),(0.0806,-0.2808,0.0251),(-0.0806,-0.2808,0.0251),(0,-0.0966,0.0317),(0.0998,-0.6581,0.0147),(-0.0979,-0.6582,0.0147),(0,0.026,0.0292),(0.1011,-1.0562,-0.0375),(-0.097,-1.0563,-0.0375),(0,0.1062,0.005),(0.1136,-1.1279,0.1052),(-0.1092,-1.128,0.1052),(0,0.3021,-0.015),(0.0547,0.2251,-0.0202),(-0.0547,0.2251,-0.0202),(0,0.3977,-0.0165),(0.1654,0.2375,-0.0169),(-0.1654,0.2375,-0.0169),(0.4334,0.2494,-0.0296),(-0.4334,0.2494,-0.0296),(0.7025,0.2534,-0.0427),(-0.7025,0.2534,-0.0427))


def convert_xyz(xyz,source_fps=20,target_fps=30):
    import numpy as np
    from scipy.spatial.transform import Rotation, Slerp
    a=np.asarray(xyz,dtype=np.float64)
    if a.ndim!=3 or a.shape[1:]!=(22,3) or not 2<=len(a)<=2000 or not np.isfinite(a).all():raise ValueError('Expected finite [frames,22,3] HumanML3D joints')
    if np.max(np.abs(a))>1000:raise ValueError('Invalid joint scale')
    rest=np.asarray(REST); children=[[k for k,p in enumerate(PARENTS) if p==j] for j in range(22)]
    # Recover only directions; align to template height with robust bone-length scale.
    lengths=np.array([np.linalg.norm(a[:,j]-a[:,p],axis=1) for j,p in enumerate(PARENTS) if p>=0])
    ref=np.array([np.linalg.norm(rest[j]-rest[p]) for j,p in enumerate(PARENTS) if p>=0])
    ratios=np.median(lengths,axis=1)/ref
    if np.any(ratios<1e-5):raise ValueError('Degenerate joint tracks')
    scale=float(np.median(ratios))
    if not .1<scale<10:raise ValueError('Unexpected skeleton scale')
    root=a[:,0]/scale-rest[0]
    # Preserve horizontal trajectory and vertical displacement. Normalize the approximate floor.
    root[:,1]-=float(np.percentile(a[:,[7,8,10,11],1]/scale,5))
    local=[]
    def unit(v):
        n=np.linalg.norm(v)
        return v/n if n>1e-9 else None
    def swing(v,w):
        v=unit(v);w=unit(w)
        if v is None or w is None:return Rotation.identity()
        cross=np.cross(v,w);d=float(np.clip(np.dot(v,w),-1,1));s=np.linalg.norm(cross)
        if s<1e-8:
            if d>0:return Rotation.identity()
            axis=np.eye(3)[np.argmin(np.abs(v))];axis=unit(np.cross(v,axis))
            return Rotation.from_rotvec(axis*np.pi)
        return Rotation.from_rotvec(cross/s*np.arctan2(s,d))
    for frame in a:
        world=[];row=[]
        for j,p in enumerate(PARENTS):
            parent=world[p] if p>=0 else Rotation.identity()
            pairs=[]
            for k in children[j]:
                v=unit(rest[k]-rest[j]);w=unit(frame[k]-frame[j])
                if v is not None and w is not None:pairs.append((v,w))
            if len(pairs)>=2 and np.linalg.matrix_rank(np.array([v for v,w in pairs]),tol=1e-3)>=2 and np.linalg.matrix_rank(np.array([w for v,w in pairs]),tol=1e-3)>=2:
                rot=Rotation.align_vectors(np.array([w for v,w in pairs]),np.array([v for v,w in pairs]))[0]
            elif pairs:
                v,w=pairs[0];rot=swing(parent.apply(v),w)*parent
            else:rot=parent
            world.append(rot);row.append((parent.inv()*rot).as_quat())
        local.append(row)
    local=np.array(local)
    old=np.arange(len(a))/source_fps
    n=max(2,round(len(a)*target_fps/source_fps));new=np.minimum(np.arange(n)/target_fps,old[-1])
    res=np.stack([Slerp(old,Rotation.from_quat(local[:,j,:]))(new).as_rotvec() for j in range(22)],axis=1)
    trans=np.stack([np.interp(new,old,root[:,d]) for d in range(3)],axis=1)
    return [{'Rh':res[i,0].tolist(),'Th':trans[i].tolist(),'poses':res[i].reshape(-1).tolist()} for i in range(n)]


def no_network():
    # Offline guard for ordinary Python networking; not a security sandbox for arbitrary native code.
    def guard(event,args):
        if event in ('socket.connect','socket.getaddrinfo','socket.gethostbyname','socket.gethostbyaddr','socket.sendto','urllib.Request'):
            raise RuntimeError('Offline CPU mode: network disabled. Download/cache official assets during setup first.')
    if hasattr(sys,'addaudithook'):sys.addaudithook(guard)
    else:raise RuntimeError('CPU runner requires Python 3.8+ for offline audit guard')


def main():
    parser=argparse.ArgumentParser()
    for k in ('repo','checkpoint','engine','prompt','output'):parser.add_argument('--'+k,required=True)
    parser.add_argument('--seconds',type=float,default=4);parser.add_argument('--seed',type=int,default=42);parser.add_argument('--cfg',type=float,default=5);parser.add_argument('--threads',type=int,default=4)
    a=parser.parse_args();repo=Path(a.repo).resolve();ckpt=Path(a.checkpoint).resolve();output=Path(a.output).resolve()
    if a.engine not in ('FREE_MDM','FREE_DIP'):raise ValueError('Unsupported engine')
    if not .5<=a.seconds<=9.8 or (a.engine=='FREE_DIP' and a.seconds<2):raise ValueError('Unsupported duration')
    os.environ.update(CUDA_VISIBLE_DEVICES='',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_DATASETS_OFFLINE='1',WANDB_MODE='disabled',MPLBACKEND='Agg')
    os.chdir(str(repo));sys.path.insert(0,str(repo));no_network()
    import torch
    import numpy as np
    torch.set_num_threads(max(1,min(32,a.threads)))
    from sample import generate
    from utils import dist_util
    # CLIP upstream explicitly converts to fp16; keep CPU encoder in float32.
    from model.mdm import MDM
    orig_clip=MDM.load_and_freeze_clip
    def cpu_clip(self, version):
        return orig_clip(self, version).float()
    MDM.load_and_freeze_clip=cpu_clip
    # Guarantee CPU even if the installed machine happens to have a GPU.
    dist_util.dev=lambda:torch.device('cpu')
    with tempfile.TemporaryDirectory(prefix='mdm_results_') as td:
        target=Path(td)/'samples'
        # Upstream parser reads args.json adjacent to checkpoint.
        sys.argv=['sample.generate','--model_path',str(ckpt),'--output_dir',str(target),'--text_prompt',a.prompt,'--num_samples','1','--num_repetitions','1','--device','-1','--motion_length',str(a.seconds),'--guidance_param',str(a.cfg),'--seed',str(a.seed)]
        if a.engine=='FREE_DIP':sys.argv.append('--autoregressive')
        class SavedMotion(Exception):pass
        def stop_preview(*args,**kwargs):raise SavedMotion()
        # Upstream persists results.npy before plotting; avoid video encoding.
        generate.plot_3d_motion=stop_preview
        try:
            with torch.no_grad():generate.main()
        except SavedMotion:pass
        p=target/'results.npy'
        if not p.is_file():raise RuntimeError('Official generator did not produce results.npy')
        # Only unpickle the file produced by our trusted upstream process in a fresh private temp directory.
        d=np.load(str(p),allow_pickle=True).item();m=np.asarray(d['motion']);n=int(d['lengths'][0])
        if m.ndim!=4 or m.shape[0]!=1 or m.shape[1:3]!=(22,3):raise ValueError('Unexpected HumanML3D output shape '+str(m.shape))
        if not 2<=n<=m.shape[-1]:raise ValueError('Invalid output length')
        frames=convert_xyz(m[0,:,:,:n].transpose(2,0,1))
        output.write_text(json.dumps({'fps':30,'frames':frames},allow_nan=False,separators=(',',':')),encoding='utf-8')
        print('Converted',len(frames),'frames; body rotation reconstruction is approximate.')
if __name__=='__main__':main()

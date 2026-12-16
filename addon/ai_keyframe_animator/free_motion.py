"""Offline motion adapter. Procedural output is NOT neural mocap.
MDM/DiP use a separately installed official HumanML3D environment.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FREE_BACKENDS = frozenset({'FREE_PROCEDURAL','FREE_MDM','FREE_DIP'})
MODEL_BACKENDS = frozenset({'FREE_MDM','FREE_DIP'})
LABELS = {'FREE_PROCEDURAL':'程序化 CPU','FREE_MDM':'MDM CPU','FREE_DIP':'DiP CPU'}
FPS=30

# Restrict the vocabulary rather than silently generating unrelated motions.
ACTIONS = [
 ('backward', '后退', ('后退','倒退','walk backward','step back','walk backwards','back away')),
 ('run','跑步',('跑步','奔跑','向前跑','run','running','jog','jogging')),
 ('walk','走路',('走路','步行','向前走','行走','walk')),
 ('turn_left','左转',('向左转','左转','左转身','turn left')),
 ('turn_right','右转',('向右转','右转','右转身','turn right')),
 ('turn','转身',('转身','转圈','turn around','turn')),
 ('raise','双手抬起',('举起双手','抬起双手','张开双臂','抬起双臂','双臂抬起','双手抬起','举手','raise both arms','raises both arms','raise arms','raises arms','raise hands','raises hands','raise both hands','raises both hands')),
 ('wave','挥手',('挥手','招手','wave','waving')),
 ('squat','下蹲',('下蹲','蹲下','深蹲','squat','crouch')),
 ('jump','跳跃',('跳跃','跳起','跳一下','jump','hop')),
 ('bow','鞠躬',('鞠躬','弯腰','bow','bend forward')),
 ('idle','站立',('站立','原地站','静止','idle','stand still','stand')),
]


def action_for(text):
    raw=text.strip().lower()
    # A single primitive per segment; longest phrase wins for overlapping variants.
    hits=[]
    for action, label, aliases in ACTIONS:
        for alias in aliases:
            if (alias in raw if re.search(r'[\u4e00-\u9fff]',alias) else re.search(r'(?<![a-z])'+re.escape(alias)+r'(?:s|ing)?(?![a-z])',raw)):
                hits.append((len(alias),action,label,alias))
    if not hits: raise ValueError('程序化引擎仅支持：走路、跑步、后退、左转、右转、转身、挥手、双手抬起、下蹲、跳跃、鞠躬、站立。其他动作请使用 MDM/DiP。')
    hits.sort(reverse=True)
    primary=hits[0]
    # Contained matches like "walk" in "walk backward" are harmless.
    if any(a != primary[1] and alias not in primary[3] for _,a,_,alias in hits[1:]):
        raise ValueError('一段程序化动作只支持一个基本动作。请选择长动作模式，每行写一个动作。')
    return primary[1],primary[2]


def segments(story,single,max_segments):
    lines=[story.strip()] if single else [p.strip() for p in re.split(r'[\n；;，,。]+',story) if p.strip()]
    if not lines or len(lines)>max(1,int(max_segments)): raise ValueError('动作片段为空或超过最大段数。每行一个动作。')
    return [(line, action_for(line)[1]) for line in lines]


def procedural(prompt, duration, seed=42):
    action,_=action_for(prompt)
    n=max(2,round(float(duration)*FPS)); frames=[]
    phase=random.Random(seed).choice((0.,math.pi))
    for i in range(n):
        t=i/FPS; u=i/max(1,n-1); ease=u*u*(3-2*u)
        pulse=math.sin(math.pi*u)**2; poses=[0.]*66
        rh=[0.,0.,0.]; th=[0.,1.128,0.]
        def j(k,x=0.,y=0.,z=0.): poses[k*3:k*3+3]=[x,y,z]
        # SMPL Y-up, +Z forward. Arm rest is T-pose; lower by +/- Z.
        j(16,z=-1.35);j(17,z=1.35)
        if action in ('walk','run','backward'):
            run=action=='run'; backwards=action=='backward'; freq=1.65 if run else .95
            p=2*math.pi*freq*t+phase
            direction=-1. if backwards else 1.
            stride=.73 if run else .39
            # Hip swing, flexed knee on swing phase, counter-swing arms.
            for side,hip,knee,ankle,shoulder,elbow in ((1,1,4,7,16,18),(-1,2,5,8,17,19)):
                s=side*math.sin(p); lift=max(0.,side*math.cos(p))
                j(hip,x=-direction*stride*s)
                j(knee,x=(.94 if run else .52)*lift)
                j(ankle,x=-.3*lift)
                # rotation about Y in T pose creates front/back swing before lowering
                j(shoulder,y=direction*(.45 if run else .22)*math.sin(p),z=-side*1.35)
                j(elbow,y=side*(-.55 if run else -.13))
            th[2]=direction*(2.1 if run else .85)*t
            th[1]+=(.035 if run else .018)*(1-math.cos(2*p))/2
            j(3,x=.10 if run else .035)
        elif action.startswith('turn'):
            angle=math.pi if action=='turn' else math.pi/2
            rh[1]=(-1 if action=='turn_right' else 1)*angle*ease
            p=2*math.pi*u
            j(4,x=.20*max(0,math.sin(p)));j(5,x=.20*max(0,-math.sin(p)))
        elif action=='raise':
            j(16,z=-1.35+2.68*pulse);j(17,z=1.35-2.68*pulse)
        elif action=='wave':
            j(17,z=1.35*(1-pulse)-.65*pulse);j(19,z=-.95*pulse+.25*pulse*math.sin(2*math.pi*2*t))
        elif action=='squat':
            j(1,x=-.82*pulse);j(2,x=-.82*pulse);j(4,x=1.45*pulse);j(5,x=1.45*pulse)
            j(7,x=-.63*pulse);j(8,x=-.63*pulse);j(3,x=.25*pulse);th[1]-=.30*pulse
        elif action=='jump':
            # A single ballistic-looking hop, with take-off/landing bend.
            a=.22;b=.78
            air=max(0., 4*(u-a)*(b-u)/(b-a)**2) if a<=u<=b else 0.
            crouch=math.sin(math.pi*u/a)**2 if u<a else math.sin(math.pi*(u-b)/(1-b))**2 if u>b else 0.
            j(1,x=-.42*crouch);j(2,x=-.42*crouch);j(4,x=.86*crouch);j(5,x=.86*crouch)
            j(7,x=-.44*crouch);j(8,x=-.44*crouch);th[1]+=.33*air-.10*crouch
            j(16,z=-1.35+1.0*air);j(17,z=1.35-1.0*air)
        elif action=='bow':
            j(3,x=.32*pulse);j(6,x=.27*pulse);j(9,x=.2*pulse)
        else:
            j(3,x=.012*math.sin(2*math.pi*.35*t));th[1]+=.005*math.sin(2*math.pi*.35*t)
        frames.append({'Rh':rh,'Th':th,'poses':poses})
    return frames


def model_paths(config):
    exe=Path(config.cpu_python).expanduser(); repo=Path(config.cpu_repo).expanduser()
    ckpt=Path(config.cpu_dip_model if config.backend=='FREE_DIP' else config.cpu_mdm_model).expanduser()
    for label,p in [('独立 Python',exe),('MDM 仓库',repo),('模型权重',ckpt)]:
        if not p.is_absolute():raise ValueError(label+' 必须填写本机绝对路径。')
    if not exe.is_file():raise ValueError('未找到独立 Python 解释器。请按 FREE_CPU_zh.md 安装。')
    if not (repo/'sample'/'generate.py').is_file():raise ValueError('MDM 仓库目录无 sample/generate.py。')
    if not ckpt.is_file() or ckpt.suffix.lower()!='.pt':raise ValueError('选择官方 .pt 权重文件。')
    if not (ckpt.parent/'args.json').is_file():raise ValueError('权重旁缺少官方 args.json。')
    args=json.loads((ckpt.parent/'args.json').read_text(encoding='utf-8'))
    if args.get('dataset')!='humanml':raise ValueError('当前只支持官方 HumanML3D 22关节权重。')
    steps=args.get('diffusion_steps');ctx=int(args.get('context_len',0))
    if config.backend=='FREE_DIP' and (steps!=10 or ctx<=0 or float(args.get('lambda_target_loc',0) or 0)>0):raise ValueError('DiP 请选择官方 10步、带前缀的无目标条件模型。')
    if config.backend=='FREE_MDM' and (steps!=50 or ctx>0):raise ValueError('MDM 请选择官方 HumanML3D 50步非自回归模型。')
    if not config.cpu_trusted:raise ValueError('请阅读安装说明，确认源码和 .pt 权重来自可信官方来源，再勾选信任本地模型。')
    return exe,repo,ckpt


def status(config):
    if config.backend=='FREE_PROCEDURAL':return '本地程序化动作就绪（无需网络、模型、Token）。'
    _,_,ckpt=model_paths(config)
    return '路径与模型类型检查通过：'+ckpt.name+'；尚未验证依赖、数据集或真实 CPU 推理。'


def identity(config):
    if config.backend=='FREE_PROCEDURAL':return 'procedural-v1'
    exe,repo,ckpt=model_paths(config)
    st=ckpt.stat();meta=(ckpt.parent/'args.json').read_bytes()
    src=repo/'sample'/'generate.py'
    return '|'.join(map(str,(config.backend,exe,repo,ckpt,st.st_size,st.st_mtime_ns,src.stat().st_mtime_ns,hashlib.sha256(meta).hexdigest())))


def offline_env(threads):
    env={k:v for k,v in os.environ.items() if not any(s in k.upper() for s in ('TOKEN','API_KEY','SECRET','PASSWORD','CREDENTIAL','PROXY','ACCESS_KEY','AUTHORIZATION'))}
    env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
    n=str(max(1,min(32,int(threads))))
    env.update(CUDA_VISIBLE_DEVICES='',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_DATASETS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',WANDB_MODE='disabled',WANDB_DISABLED='true',TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS=n,MKL_NUM_THREADS=n,OPENBLAS_NUM_THREADS=n,PYTHONUNBUFFERED='1',PYTHONUTF8='1',MPLBACKEND='Agg')
    return env


def generate(config,prompt,duration,seed,cancel,progress):
    if cancel and cancel.is_set():raise ValueError('用户已取消。')
    if config.backend=='FREE_PROCEDURAL':return procedural(prompt,duration,seed)
    if re.search(r'[\u4e00-\u9fff]',prompt):raise ValueError('MDM/DiP 离线推理使用英文提示词；不调用翻译或导演 API。')
    exe,repo,ckpt=model_paths(config)
    if duration>9.8:raise ValueError('MDM/DiP 单段限制 9.8 秒，请使用长动作分段。')
    if config.backend=='FREE_DIP' and duration<2:raise ValueError('DiP 请使用至少 2 秒的片段。')
    with tempfile.TemporaryDirectory(prefix='ai_motion_cpu_') as folder:
        out=Path(folder)/'motion.json';log=Path(folder)/'runtime.log'
        runner=Path(__file__).with_name('mdm_cpu_runner.py')
        # Keep the output outside upstream repo; no shell, no server, no credentials.
        cmd=[str(exe),'-u',str(runner),'--repo',str(repo),'--checkpoint',str(ckpt),'--engine',config.backend,'--prompt='+prompt,'--seconds',str(duration),'--seed',str(seed),'--cfg',str(config.cfg_scale),'--threads',str(config.cpu_threads),'--output',str(out)]
        if progress:progress('本地 CPU 推理中；不会请求云端。')
        start=time.monotonic();last=''
        with log.open('wb') as fp:
            proc=subprocess.Popen(cmd,cwd=str(repo),env=offline_env(config.cpu_threads),stdin=subprocess.DEVNULL,stdout=fp,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                while proc.poll() is None:
                    if cancel and cancel.is_set():raise ValueError('用户已取消 CPU 推理。')
                    if time.monotonic()-start>config.timeout:raise ValueError('本地 CPU 推理超时，可增加等待上限。')
                    if progress:
                        with log.open('rb') as rd:
                            rd.seek(max(0,log.stat().st_size-4096));tail=rd.read().decode('utf-8','replace')
                        lines=[s.strip() for s in re.split(r'[\r\n]',tail) if s.strip()]
                        msg=lines[-1][:180] if lines else '正在加载本地模型'
                        if msg!=last:progress('CPU: '+msg);last=msg
                    time.sleep(.25)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        if proc.returncode or not out.is_file():
            with log.open('rb') as rd:
                rd.seek(max(0,log.stat().st_size-6000));tail=rd.read().decode('utf-8','replace')
            raise ValueError('本地推理失败；未切换云端。\n'+tail[-3500:])
        doc=json.loads(out.read_text(encoding='utf-8'))
        return doc['frames']

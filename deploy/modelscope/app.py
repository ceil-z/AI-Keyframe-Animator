"""Authenticated Gradio motion service for the AI Keyframe Animator 3.3.6 add-on.

No shared service credentials. No remote inference fallback. The owner prepares
models and selects a suitable Studio GPU. The model is loaded inside generation
(not startup), and by default released after every request for dynamic GPU use.
"""
import gc
import hmac
import math
import os
import sys
import threading
import traceback

from prepare_models import MODEL,MODELS,REPO,checkpoint_dir,license_accepted,prepare,weights_present
from smpl_format import motion_document

PROTOCOL="ai-animator-ms-motion-v1"
LOCK=threading.Lock()
_RUNTIME=None

def reply(ok,**fields):
    return {"protocol":PROTOCOL,"ok":ok,"model":MODEL,**fields}

def authorized(key):
    expected=os.environ.get("AI_MOTION_ACCESS_KEY","").strip()
    if len(expected)<24 or expected.startswith(("hf_","sk-","ms-")):
        return False
    return isinstance(key,str) and hmac.compare_digest(key.strip().encode("utf-8"),expected.encode("utf-8"))

def preflight(key):
    if not authorized(key):return reply(False,code="AUTH")
    if not license_accepted():return reply(False,code="LICENSE")
    if MODEL not in MODELS:return reply(False,code="NOT_READY")
    return None

def health(key):
    denied=preflight(key)
    if denied:return denied
    return reply(True,weights_present=weights_present(),loaded=_RUNTIME is not None)

def prepare_endpoint(key):
    denied=preflight(key)
    if denied:return denied
    if not LOCK.acquire(blocking=False):return reply(False,code="BUSY")
    try:
        revision=prepare()
        return reply(True,weights_present=True,revision=revision)
    except Exception:
        traceback.print_exc()
        return reply(False,code="PREPARE")
    finally:
        LOCK.release()

def run_inference(prompt,duration,seed,cfg):
    global _RUNTIME
    # Verify GPU in the request, not outside xGPU allocation.
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU not available in this request")
    env_updates={"USE_HF_MODELS":"0","DISABLE_PROMPT_ENGINEERING":"True",
                 "HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1"}
    original_env={k:os.environ.get(k) for k in env_updates}
    os.environ.update(env_updates)
    old_dir=os.getcwd()
    repo=str(REPO)
    keep=os.environ.get("AI_MOTION_KEEP_MODEL","0")=="1"
    pipeline=None
    result=None
    try:
        os.chdir(repo)
        if repo not in sys.path:sys.path.insert(0,repo)
        from hymotion.utils import t2m_runtime
        from hymotion.pipeline.body_model import construct_smpl_data_dict
        t2m_runtime._get_local_ip=lambda:"127.0.0.1"
        if _RUNTIME is None:
            path=checkpoint_dir()
            _RUNTIME=t2m_runtime.T2MRuntime(
                config_path=str(path/"config.yml"),ckpt_name=str(path/"latest.ckpt"),
                skip_text=False,device_ids=[0],force_cpu=False,
                disable_prompt_engineering=True,skip_model_loading=False)
        pipeline=_RUNTIME.pipelines[0]
        pipeline.eval()
        with torch.inference_mode():
            result=pipeline.generate(prompt,[seed],duration,cfg_scale=cfg,
                                     use_special_game_feat=False)
            smpl=construct_smpl_data_dict(result["rot6d"][0].detach().cpu().clone(),
                                          result["transl"][0].detach().cpu().clone())
        return motion_document(smpl)
    except Exception:
        _RUNTIME=None
        raise
    finally:
        os.chdir(old_dir)
        pipeline=None
        result=None
        if not keep:
            _RUNTIME=None
        gc.collect()
        try:
            torch.cuda.empty_cache()
        except Exception:
            pass
        for k,v in original_env.items():
            if v is None:os.environ.pop(k,None)
            else:os.environ[k]=v

def generate(key,model,prompt,duration,seed,cfg):
    denied=preflight(key)
    if denied:return denied
    if model!=MODEL or not isinstance(prompt,str) or not prompt.strip() or len(prompt)>3000:
        return reply(False,code="INPUT")
    try:
        duration=float(duration);cfg=float(cfg);seed_n=float(seed)
        if not (math.isfinite(duration) and math.isfinite(cfg) and math.isfinite(seed_n)
                and .5<=duration<=12 and 1<=cfg<=10 and seed_n==int(seed_n)
                and 0<=seed_n<2147483647):
            return reply(False,code="INPUT")
        seed=int(seed_n)
    except (ValueError,OverflowError,TypeError):
        return reply(False,code="INPUT")
    if not weights_present():return reply(False,code="NOT_READY")
    if not LOCK.acquire(blocking=False):return reply(False,code="BUSY")
    try:
        motion=run_inference(prompt.strip(),duration,seed,cfg)
        return reply(True,motion=motion)
    except Exception as exc:
        traceback.print_exc()
        text=str(exc).lower()
        code="GPU" if ("out of memory" in text or "cuda gpu not available" in text
                       or type(exc).__name__=="OutOfMemoryError") else "INFERENCE"
        return reply(False,code=code)
    finally:
        LOCK.release()

def build_app():
    import gradio as gr
    with gr.Blocks(title="AI Motion Studio / HY-Motion") as demo:
        gr.Markdown("# AI Motion Studio · HY-Motion\n"
            "自有或授权算力的动作生成服务。先配置密文、确认上游许可并准备模型。"
            "GPU 资源及费用以魔搭平台为准。")
        gr.Markdown("当前模型："+MODEL+"。动态 GPU 默认每次请求内加载、结束后释放。")
        key=gr.Textbox(label="创空间独立访问密钥",type="password")
        with gr.Row():
            check=gr.Button("检查配置与权重（不推理）")
            prep=gr.Button("准备模型（下载数十GB，先确认资源与许可）")
        status_output=gr.JSON(label="状态")
        model=gr.Dropdown(choices=sorted(MODELS),value=MODEL,interactive=False,label="动作模型")
        prompt=gr.Textbox(label="英文动作描述",value="A person slowly raises both arms.",lines=3)
        with gr.Row():
            duration=gr.Slider(.5,12,value=2,step=.1,label="时长（秒）")
            seed=gr.Number(value=42,precision=0,label="Seed")
            cfg=gr.Slider(1,10,value=5,step=.1,label="CFG")
        go=gr.Button("生成 SMPL-H 骨骼动作",variant="primary")
        output=gr.JSON(label="动作数据 / 错误码")
        check.click(health,[key],status_output,api_name="ai_motion_health",concurrency_limit=1)
        prep.click(prepare_endpoint,[key],status_output,api_name="ai_motion_prepare",
                   concurrency_limit=1,concurrency_id="motion_worker")
        go.click(generate,[key,model,prompt,duration,seed,cfg],output,api_name="ai_motion_generate",
                 concurrency_limit=1,concurrency_id="motion_worker")
    return demo.queue(max_size=8,default_concurrency_limit=1)

if __name__=="__main__":
    build_app().launch(server_name="0.0.0.0",server_port=7860,show_error=False,share=False)

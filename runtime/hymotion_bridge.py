"""Loopback-only, single-worker HY-Motion bridge. Model loads on first real job.
Run with a Python environment prepared for Tencent HY-Motion. No API keys required.
"""
import argparse, json, math, os, sys, threading, uuid, traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from smpl_format import motion_document

class MotionEngine:
    def __init__(self,repo,model,device):
        self.repo=Path(repo).resolve()
        self.model=model
        self.device=device
        self.model_path=self.repo/"ckpts"/"tencent"/model
        self.runtime=None
        self.jobs={}
        self.lock=threading.Lock()
        self.busy=False
    def weights_present(self):
        p=self.model_path
        return (p/"config.yml").is_file() and (p/"latest.ckpt").is_file()
    def run(self,job,prompt,duration,seed,cfg):
        try:
            if self.runtime is None:
                self.jobs[job]["status"]="loading model"
                os.chdir(self.repo);sys.path.insert(0,str(self.repo))
                os.environ["USE_HF_MODELS"]="0"
                os.environ["DISABLE_PROMPT_ENGINEERING"]="True"
                import torch
                from hymotion.utils import t2m_runtime
                # Windows hostname has different flags; the address is informational only.
                t2m_runtime._get_local_ip=lambda:"127.0.0.1"
                if self.device=="cuda" and not torch.cuda.is_available():
                    raise RuntimeError("CUDA was selected but torch.cuda.is_available() is false")
                if not self.weights_present():raise FileNotFoundError("Missing motion checkpoint/config")
                for n in ("Qwen3-8B","clip-vit-large-patch14"):
                    if not (self.repo/"ckpts"/n/"config.json").is_file():raise FileNotFoundError("Missing text encoder "+n)
                self.runtime=t2m_runtime.T2MRuntime(config_path=str(self.model_path/"config.yml"),
                    ckpt_name=str(self.model_path/"latest.ckpt"),skip_text=False,
                    device_ids=[0] if self.device=="cuda" else None,force_cpu=self.device=="cpu",
                    disable_prompt_engineering=True,skip_model_loading=False)
            self.jobs[job]["status"]="generating"
            # Use the official pipeline and converter, avoiding the UI HTML/FBX SDK.
            import torch
            from hymotion.pipeline.body_model import construct_smpl_data_dict
            pipeline=self.runtime.pipelines[0]
            pipeline.eval()
            with torch.inference_mode():
                result=pipeline.generate(prompt,[seed],duration,cfg_scale=cfg,use_special_game_feat=False)
                smpl=construct_smpl_data_dict(result["rot6d"][0].detach().cpu().clone(),result["transl"][0].detach().cpu().clone())
            doc=motion_document(smpl)
            with self.lock:self.jobs[job]={"status":"done","motion":doc}
        except Exception as e:
            traceback.print_exc()
            with self.lock:self.jobs[job]={"status":"error","error":f"{type(e).__name__}: {e}"[:2000]}
        finally:
            with self.lock:self.busy=False
    def submit(self,d):
        if not isinstance(d,dict):raise ValueError("Expected object")
        p=d.get("prompt")
        if not isinstance(p,str) or not p.strip() or len(p)>3000:raise ValueError("Invalid prompt")
        duration=float(d["duration"]);cfg=float(d["cfg_scale"]);seed=int(d["seed"])%2147483647
        if not (.5<=duration<=12 and 1<=cfg<=10):raise ValueError("Invalid duration or CFG")
        if not self.weights_present():raise ValueError("Missing weights")
        with self.lock:
            if self.busy:raise RuntimeError("Another local inference is active")
            while len(self.jobs)>=4:self.jobs.pop(next(iter(self.jobs)))
            job=uuid.uuid4().hex
            self.jobs[job]={"status":"queued"};self.busy=True
        threading.Thread(target=self.run,args=(job,p.strip(),duration,seed,cfg),daemon=True).start()
        return job

def make_handler(engine):
    class Handler(BaseHTTPRequestHandler):
        def allowed(self):
            host=self.headers.get("Host","").split(":")[0].lower()
            return host in ("127.0.0.1","localhost") and not self.headers.get("Origin")
        def reply(self,code,obj):
            data=json.dumps(obj,ensure_ascii=False,allow_nan=False).encode("utf-8")
            self.send_response(code);self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store");self.end_headers()
            try:self.wfile.write(data)
            except (BrokenPipeError,ConnectionResetError):pass
        def do_GET(self):
            if not self.allowed():return self.reply(403,{"error":"Loopback requests only"})
            if self.path=="/health":
                return self.reply(200,{"protocol":"ai-animator-hymotion-v1","device":engine.device,
                    "model":engine.model,"loaded":engine.runtime is not None,"weights_present":engine.weights_present(),"busy":engine.busy})
            if self.path.startswith("/v1/jobs/"):
                job=self.path.split("/")[-1]
                with engine.lock:row=engine.jobs.get(job)
                return self.reply(200 if row else 404,row or {"error":"Unknown job"})
            self.reply(404,{"error":"Unknown endpoint"})
        def do_POST(self):
            if not self.allowed():return self.reply(403,{"error":"Loopback requests only"})
            if self.path!="/v1/jobs":return self.reply(404,{"error":"Unknown endpoint"})
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=16384 or "application/json" not in self.headers.get("Content-Type",""):raise ValueError("Invalid JSON request")
                job=engine.submit(json.loads(self.rfile.read(n)))
                self.reply(202,{"id":job})
            except RuntimeError as e:self.reply(409,{"error":str(e)})
            except Exception as e:self.reply(400,{"error":str(e)})
    return Handler
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--repo",required=True);p.add_argument("--device",choices=("cuda","cpu"),required=True)
    p.add_argument("--model",choices=("HY-Motion-1.0","HY-Motion-1.0-Lite"),default="HY-Motion-1.0-Lite")
    p.add_argument("--port",type=int,default=7861)
    a=p.parse_args()
    engine=MotionEngine(a.repo,a.model,a.device)
    if not engine.weights_present():raise SystemExit("Missing HY-Motion checkpoint/config. Run Setup again.")
    print(f"AI Animator bridge http://127.0.0.1:{a.port}, {a.device}, {a.model}",flush=True)
    ThreadingHTTPServer(("127.0.0.1",a.port),make_handler(engine)).serve_forever()
if __name__=="__main__":main()

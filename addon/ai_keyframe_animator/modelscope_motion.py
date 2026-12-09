"""ModelScope Studio transport for AI Motion v1. Standard library only."""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from .local_motion_backends import validate_motion

BACKEND="HY_MOTION_MODELSCOPE"
PROTOCOL="ai-animator-ms-motion-v1"
MAX_BODY=32*1024*1024

class StudioError(RuntimeError):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise StudioError("服务返回重定向；请填写创空间实际运行地址，而非项目主页。未转发访问密钥。")

def studio_url(value):
    value=(value or "").strip().rstrip("/")
    try:
        u=urllib.parse.urlsplit(value)
        port=u.port
    except ValueError as exc:
        raise StudioError("魔搭运行地址格式无效") from exc
    if (not u.hostname or u.username or u.password or u.query or u.fragment
        or u.path not in ("","/") or any(c.isspace() for c in value)):
        raise StudioError("请填写实际 Gradio 根地址，不含路径、用户名、查询参数或片段。")
    if u.scheme!="https" and not (u.scheme=="http" and u.hostname in ("localhost","127.0.0.1")):
        raise StudioError("远程创空间必须使用 HTTPS；仅本机测试允许 HTTP。")
    if u.hostname.lower() in ("modelscope.cn","www.modelscope.cn","modelscope.ai","www.modelscope.ai","huggingface.co") or u.hostname.lower().endswith(".hf.space"):
        raise StudioError("请输入部署后的独立服务运行地址，不是模型/创空间主页或 HF Space。")
    return value

def _opener(proxy):
    proxy=(proxy or "").strip()
    if proxy.upper()=="DIRECT":
        handler=urllib.request.ProxyHandler({})
    elif proxy:
        if urllib.parse.urlsplit(proxy).scheme not in ("http","https"):
            raise StudioError("魔搭代理地址应为 HTTP/HTTPS 或 DIRECT。")
        handler=urllib.request.ProxyHandler({"http":proxy,"https":proxy})
    else:
        handler=urllib.request.ProxyHandler()
    return urllib.request.build_opener(handler,NoRedirect())

def _call(config,endpoint,args,timeout,cancel=None,progress=None):
    base=studio_url(config.base_url)
    # This is a dedicated deployment key; do not use HF/ModelScope/LLM account keys.
    key=(config.auth_token or "").strip()
    if len(key)<24 or key.startswith(("hf_","sk-","ms-")):
        raise StudioError("请填写创空间独立访问密钥（至少24字符），不是平台账户 Token。")
    opener=_opener(config.proxy_url)
    deadline=time.monotonic()+float(timeout)
    def check():
        if cancel and cancel.is_set():
            raise StudioError("已停止等待；服务端任务可能仍在执行。")
        if time.monotonic()>=deadline:
            raise StudioError("魔搭任务等待超时；请查看创空间日志，勿盲目重复提交。")
    def request(path,body=None,accept="application/json"):
        check()
        req=urllib.request.Request(base+path,data=body,headers={
            "Content-Type":"application/json","Accept":accept,
            "User-Agent":"AI-Keyframe-Animator/4.2.0"})
        try:
            return opener.open(req,timeout=max(1,min(60,deadline-time.monotonic())))
        except urllib.error.HTTPError as exc:
            if exc.code in (401,403): hint="请检查创空间访问权限和独立密钥。"
            elif exc.code in (404,405): hint="请核对实际运行地址和 Gradio API 版本。"
            elif exc.code==429: hint="服务限流或配额不足，请按平台提示处理。"
            elif exc.code in (502,503,504): hint="创空间可能休眠、构建中或资源不足，请查看运行日志。"
            else: hint="请检查服务端日志。"
            raise StudioError(f"魔搭服务 HTTP {exc.code}：{hint}") from None
        except StudioError:
            raise
        except (OSError,ValueError) as exc:
            # Do not include request bodies/keys or proxy credentials in errors.
            raise StudioError(f"魔搭连接失败（{type(exc).__name__}）。请检查网络与服务状态。") from None
    path="/gradio_api/call/"+endpoint
    payload=json.dumps({"data":[key]+list(args)},ensure_ascii=False,allow_nan=False).encode("utf-8")
    # Never re-submit a POST automatically: it might already have started a charged job.
    with request(path,payload) as response:
        raw=response.read(64*1024+1)
    if len(raw)>64*1024:
        raise StudioError("提交响应过大")
    try:
        job=json.loads(raw).get("event_id")
    except (ValueError,AttributeError):
        raise StudioError("返回内容不是 Gradio API JSON；请从创空间的 API 页面复制运行地址。") from None
    if not isinstance(job,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",job):
        raise StudioError("魔搭未返回有效任务编号")
    if progress:progress("魔搭任务已提交，等待云端排队/推理；不会重复提交")
    try:
        with request(path+"/"+job,accept="text/event-stream") as response:
            event=None;parts=[];total=0
            while True:
                check()
                raw=response.readline(MAX_BODY+1)
                if not raw:
                    break
                total+=len(raw)
                if total>MAX_BODY:
                    raise StudioError("魔搭返回的数据超过32MB")
                line=raw.decode("utf-8").rstrip("\r\n")
                if line.startswith("event:"):
                    event=line[6:].strip()
                elif line.startswith("data:"):
                    parts.append(line[5:].lstrip(" "))
                elif not line:
                    if event=="complete":
                        try:
                            result=json.loads("\n".join(parts))
                        except ValueError:
                            raise StudioError("魔搭完成事件 JSON 无效") from None
                        if not isinstance(result,list) or len(result)!=1 or not isinstance(result[0],dict):
                            raise StudioError("魔搭返回协议不匹配；请安装配套创空间部署包。")
                        result=result[0]
                        if result.get("protocol")!=PROTOCOL:
                            raise StudioError("魔搭服务版本不兼容")
                        if result.get("ok") is not True:
                            # Stable error codes only; avoid echoing arbitrary server messages.
                            code=result.get("code")
                            messages={
                                "AUTH":"创空间访问密钥错误或未配置。",
                                "LICENSE":"部署者尚未确认模型许可。",
                                "NOT_READY":"模型或依赖尚未准备完成，请在创空间点击准备模型。",
                                "GPU":"云端没有可用的兼容 GPU 或显存不足。",
                                "INPUT":"动作提示词、时长、种子或CFG不合法。",
                                "BUSY":"服务正在处理其他任务。",
                                "INFERENCE":"模型推理失败，请查看创空间运行日志。",
                                "PREPARE":"下载或准备模型失败，请查看创空间运行日志。"}
                            raise StudioError(messages.get(code,"魔搭后端拒绝任务，请查看运行日志。"))
                        return result
                    if event=="error":
                        raise StudioError("创空间任务失败或平台 GPU 配额不足，请查看创空间日志。")
                    if event in ("heartbeat","generating") and progress:
                        progress("魔搭云端正在排队或生成骨骼动作...")
                    event=None;parts=[]
    except StudioError:
        raise
    except (OSError,ValueError) as exc:
        raise StudioError(f"等待魔搭任务结果失败（{type(exc).__name__}）。任务可能仍在运行；未重新提交。") from None
    raise StudioError("魔搭结果流提前结束；请检查服务端任务状态。")

def status(config):
    result=_call(config,"ai_motion_health",[],45)
    if result.get("model")!=config.local_model:
        raise StudioError("插件所选模型与创空间配置不一致")
    if not result.get("weights_present"):
        raise StudioError("访问密钥及接口检查通过，但模型尚未准备；请打开创空间网页完成准备。")
    return "魔搭接口、独立密钥及模型文件检查通过（尚未进行 GPU 推理实测）。"

def generate(config,prompt,duration,seed,cfg,cancel=None,progress=None):
    result=_call(config,"ai_motion_generate",[config.local_model,prompt,duration,int(seed)%2147483647,cfg],
                 max(60,float(config.timeout)),cancel,progress)
    if result.get("model")!=config.local_model:
        raise StudioError("返回的模型与请求不一致")
    return validate_motion(result.get("motion"))

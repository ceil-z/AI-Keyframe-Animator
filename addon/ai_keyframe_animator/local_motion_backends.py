"""Local HY-Motion transports. No Blender or ML imports; local-only, no cloud credentials."""
import json, math, time, uuid, urllib.request, urllib.error, urllib.parse

BRIDGE="HY_MOTION_LOCAL_BRIDGE"
COMFY="HY_MOTION_COMFYUI"
LOCAL_BACKENDS={BRIDGE,COMFY}
class BackendError(RuntimeError):pass
def local_url(url):
    u=urllib.parse.urlsplit(url.strip().rstrip("/"))
    if u.scheme!="http" or u.hostname not in ("127.0.0.1","localhost") or u.username or u.password or u.query or u.fragment or u.path not in ("","/"):
        raise BackendError("本地后端仅允许 HTTP loopback 根地址，例如 http://127.0.0.1:7861")
    return url.strip().rstrip("/")
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise BackendError("本地服务不允许 HTTP 重定向")
def request_json(base,path,body=None,timeout=15):
    base=local_url(base)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    req=urllib.request.Request(base+path,data=None if body is None else json.dumps(body,allow_nan=False).encode(),
       headers={"Content-Type":"application/json","Accept":"application/json"})
    try:
        with opener.open(req,timeout=timeout) as r:
            raw=r.read(32*1024*1024+1)
            if len(raw)>32*1024*1024:raise BackendError("后端 JSON 响应超过 32 MB")
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        raise BackendError(f"HTTP {e.code}: "+e.read(4096).decode("utf-8","replace")) from e
    except (OSError,ValueError) as e:raise BackendError(str(e)) from e
def validate_motion(doc):
    if not isinstance(doc,dict) or doc.get("format")!="hymotion_smplh_v1" or float(doc.get("fps",0))!=30.:
        raise BackendError("后端必须返回 30 FPS SMPL-H 数据")
    rows=doc.get("frames")
    if not isinstance(rows,list) or not 2<=len(rows)<=3600:raise BackendError("后端动作帧数不合法")
    for row in rows:
        if not isinstance(row,dict):raise BackendError("动作帧结构错误")
        for k,n in (("Rh",3),("Th",3),("poses",156)):
            arr=row.get(k)
            if not isinstance(arr,list) or len(arr)!=n or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in arr):
                raise BackendError("无效骨骼数据："+k)
    return rows
CLASSES=("HYMotionLoadLLMGGUF","HYMotionLoadNetwork","HYMotionEncodeText","HYMotionGenerate","AIAnimatorSMPLHOutput")
def schema_choice(info,node,field):
    try:
        return info[node]["input"]["required"][field][0]
    except (KeyError,TypeError,IndexError):raise BackendError(f"ComfyUI 缺少兼容节点/字段 {node}.{field}")
def choose_value(values,preferred,description):
    if not isinstance(values,list):raise BackendError("节点字段不是选项列表："+description)
    if preferred in values:return preferred
    # exact base filename match only; don't silently change to different encoder.
    candidates=[x for x in values if isinstance(x,str) and x.replace("\\","/").split("/")[-1].lower()==preferred.lower()]
    if len(candidates)==1:return candidates[0]
    raise BackendError(f"未找到 {description}：{preferred}；节点可用选项 {str(values)[:400]}")
def make_comfy_graph(info,model,encoder,prompt,duration,seed,cfg):
    for n in CLASSES:
        if n not in info:raise BackendError("ComfyUI 缺少节点 "+n+"；请安装 HY-Motion 和本发行包输出节点后重启")
    gg=choose_value(schema_choice(info,CLASSES[0],"gguf_file"),encoder,"GGUF 编码器")
    mn=choose_value(schema_choice(info,CLASSES[1],"model_name"),model,"动作模型")
    fields=info[CLASSES[0]]["input"]["required"]
    loader={"gguf_file":gg}
    if "device_strategy" in fields:loader["device_strategy"]=choose_value(fields["device_strategy"][0],"cpu","编码器设备")
    elif "offload_to_cpu" in fields:loader["offload_to_cpu"]=True
    else:raise BackendError("不支持此版本 GGUF 加载节点：没有 CPU 卸载参数")
    return {"1":{"class_type":CLASSES[0],"inputs":loader},
            "2":{"class_type":CLASSES[1],"inputs":{"model_name":mn}},
            "3":{"class_type":CLASSES[2],"inputs":{"llm":["1",0],"text":prompt}},
            "4":{"class_type":CLASSES[3],"inputs":{"network":["2",0],"conditioning":["3",0],"duration":float(duration),"seed":int(seed)%2147483647,"cfg_scale":float(cfg),"num_samples":1}},
            "5":{"class_type":CLASSES[4],"inputs":{"motion_data":["4",0]}}}
def status(config):
    base=local_url(config.base_url)
    if config.backend==BRIDGE:
        d=request_json(base,"/health")
        if d.get("protocol")!="ai-animator-hymotion-v1" or not d.get("weights_present"):raise BackendError("本机桥接未就绪或模型文件缺失")
        if d.get("model")!=config.local_model:raise BackendError("桥接模型与 Blender 设置不一致，请应用安装配置或重新启动服务")
        return f"本地桥接已连接：{d.get('device')} / {d.get('model')}；模型{('已加载' if d.get('loaded') else '将在首次生成加载')}（未进行推理实测）"
    if config.backend==COMFY:
        info=request_json(base,"/object_info")
        make_comfy_graph(info,config.local_model,config.gguf_name,"A person stands.",2,42,5)
        return "ComfyUI 节点与模型选项检查通过；尚未进行模型推理"
    raise BackendError("未知本地后端")
def generate(config,prompt,duration,seed,cfg,cancel_event=None,progress=None):
    base=local_url(config.base_url)
    deadline=time.monotonic()+max(60.,float(config.timeout))
    def check():
        if cancel_event and cancel_event.is_set():raise BackendError("已停止等待；本地后端可能仍在运行，请在对应后端停止任务")
        if time.monotonic()>=deadline:raise BackendError("本地推理等待超时；检查后端日志，低配置设备可增大本地超时")
    def report(s):
        if progress:progress(s)
    check()
    if config.backend==BRIDGE:
        status(config)
        response=request_json(base,"/v1/jobs",{"prompt":prompt,"duration":duration,"seed":seed,"cfg_scale":cfg})
        job=response.get("id")
        if not isinstance(job,str) or len(job)!=32 or any(c not in "0123456789abcdef" for c in job):raise BackendError("无效本地任务 ID")
        while True:
            check()
            d=request_json(base,"/v1/jobs/"+job)
            if d.get("status")=="done":return validate_motion(d["motion"])
            if d.get("status")=="error":raise BackendError(str(d.get("error","本地推理失败")))
            report("本地 HY-Motion "+str(d.get("status","running"))+"；请查看后端日志")
            time.sleep(1)
    elif config.backend==COMFY:
        info=request_json(base,"/object_info")
        graph=make_comfy_graph(info,config.local_model,config.gguf_name,prompt,duration,seed,cfg)
        check()
        r=request_json(base,"/prompt",{"prompt":graph,"client_id":str(uuid.uuid4())})
        pid=r.get("prompt_id")
        if not isinstance(pid,str) or not pid or len(pid)>100:raise BackendError("ComfyUI 拒绝工作流："+str(r)[:500])
        while True:
            check()
            history=request_json(base,"/history/"+urllib.parse.quote(pid,safe=""))
            h=history.get(pid)
            if h:
                st=h.get("status",{})
                if st.get("status_str")=="error":raise BackendError("ComfyUI 推理错误："+str(st.get("messages",[]))[-1600:])
                out=h.get("outputs",{}).get("5",{}).get("motion_json")
                if out:return validate_motion(json.loads(out[0]))
                if st.get("completed"):raise BackendError("ComfyUI 完成但未返回 SMPL-H 数据")
            report("ComfyUI 本地排队/推理；可查看控制台")
            time.sleep(1)
    else:raise BackendError("未知本地后端")

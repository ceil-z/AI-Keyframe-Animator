"""Versioned editable clip recipes; no network, API keys or animation binaries."""
import json
import math
import os
import tempfile
from datetime import datetime
from pathlib import Path

FORMAT = "ai_keyframe_animator.stitch_recipe"
VERSION = 1
FIELDS = ("name","filepath","trim_start","trim_end","speed","blend_frames",
          "blend_mode","align_position","align_yaw")
SETTINGS = {
    "stitch_start_frame": (1, -100000, 100000),
    "stitch_arm_spread_deg": (8.0, -15.0, 35.0),
    "stitch_search_frames": (12, 0, 60),
    "stitch_adaptive_transition": (True, None, None),
    "stitch_foot_lock": (True, None, None),
    "stitch_auto_ground_seams": (True, None, None),
    "stitch_keep_current_pos": (False, None, None),
}
DEFAULTS = {"name":"","filepath":"","trim_start":0,"trim_end":0,"speed":1.0,
            "blend_frames":10,"blend_mode":"SMART","align_position":True,"align_yaw":True}

def _num(value, default, lo, hi):
    if type(value) not in (int,float) or not math.isfinite(value):
        raise ValueError("数值参数无效")
    if not lo <= value <= hi:
        raise ValueError(f"参数超出范围 {lo}~{hi}: {value}")
    if type(default) is int and value != int(value):
        raise ValueError("帧数必须为整数")
    return type(default)(value)

def _bool(value):
    if type(value) is not bool:
        raise ValueError("开关参数必须是 true 或 false")
    return value

def _str(value):
    if not isinstance(value,str) or "\0" in value:
        raise ValueError("无效的文本或文件路径")
    return value

def clip_dict(item, resolve=lambda p:p):
    result={k:getattr(item,k) for k in FIELDS}
    result["filepath"]=resolve(result["filepath"]) if result["filepath"] else ""
    return result

def normalize_clip(item, folder=None):
    if not isinstance(item,dict):
        raise ValueError("动作条目必须为对象")
    d={**DEFAULTS, **{k:item[k] for k in FIELDS if k in item}}
    d["name"]=_str(d["name"])
    d["filepath"]=_str(d["filepath"])
    # Optional relative path is only used when it points to an existing file.
    if folder is not None:
        rel=item.get("relative_path")
        if rel:
            candidate=Path(folder)/_str(rel)
            if candidate.is_file():
                d["filepath"]=str(candidate.resolve())
        if d["filepath"] and not Path(d["filepath"]).is_absolute():
            d["filepath"]=str((Path(folder)/d["filepath"]).resolve())
    for k,lo,hi in [("trim_start",0,5000),("trim_end",0,5000),("speed",.2,4.0),("blend_frames",0,120)]:
        d[k]=_num(d[k],DEFAULTS[k],lo,hi)
    if d["blend_mode"] not in {"SMART","CROSSFADE","BRIDGE"}:
        raise ValueError("未知的动作过渡模式")
    for k in ("align_position","align_yaw"):
        d[k]=_bool(d[k])
    return d

def capture(props, scene=None, resolve=lambda p:p):
    result={"format":FORMAT,"version":VERSION,
            "name":str(props.stitch_recipe_name or "长动作"),
            "clips":[clip_dict(it,resolve) for it in props.stitch_clips],
            "settings":{k:getattr(props,k) for k in SETTINGS},
            "active_index":int(props.stitch_active_index)}
    if scene is not None:
        result["fps"]=int(scene.render.fps)
        result["fps_base"]=float(scene.render.fps_base)
    return result

def validate(data, folder=None):
    if not isinstance(data,dict) or data.get("format")!=FORMAT or data.get("version")!=VERSION:
        raise ValueError("不是受支持的 AI 动作拼接方案（需要版本 1）")
    if not isinstance(data.get("clips"),list) or not data["clips"]:
        raise ValueError("拼接方案中没有动作")
    clips=[normalize_clip(it,folder) for it in data["clips"]]
    settings=data.get("settings",{})
    if not isinstance(settings,dict):
        raise ValueError("方案设置格式错误")
    normalized={}
    for key,(default,lo,hi) in SETTINGS.items():
        val=settings.get(key,default)
        normalized[key]=_bool(val) if type(default) is bool else _num(val,default,lo,hi)
    active=data.get("active_index",0)
    if type(active) is not int:
        raise ValueError("队列选中索引无效")
    result={"format":FORMAT,"version":VERSION,"name":_str(data.get("name","长动作")),
            "clips":clips,"settings":normalized,"active_index":max(0,min(len(clips)-1,active))}
    if "fps" in data:
        result["fps"]=_num(data["fps"],30,1,100000)
        result["fps_base"]=_num(data.get("fps_base",1.0),1.0,0.001,100000)
    return result

def dumps(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def _replace(props,data):
    props.stitch_clips.clear()
    for entry in data["clips"]:
        item=props.stitch_clips.add()
        for key in FIELDS:
            setattr(item,key,entry[key])
    for key,val in data["settings"].items():
        setattr(props,key,val)
    props.stitch_active_index=data["active_index"]
    props.stitch_recipe_name=data["name"]
    props.stitch_queue_search=""
    props.stitch_show_queue=True

def restore(props,data):
    # Validate before making any edits.
    new=validate(data)
    old=capture(props)
    try:
        _replace(props,new)
    except Exception:
        _replace(props,old)
        raise
    return len(new["clips"])

def snapshot(props,scene,resolve,label="",action_name="",force=False):
    if not len(props.stitch_clips):
        return None
    data=validate(capture(props,scene,resolve))
    payload=dumps(data)
    # Avoid duplicating unchanged automatic backups, but retain each baked revision.
    if not force and not action_name:
        for i in range(len(props.stitch_recipes)-1,-1,-1):
            it=props.stitch_recipes[i]
            if it.payload==payload:
                props.stitch_recipe_index=i
                return it
    item=props.stitch_recipes.add()
    try:
        stem=label or data["name"] or "长动作"
        stamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        title=f"{stem} | {stamp}"
        names={it.name for it in props.stitch_recipes if it.name}
        candidate=title
        i=2
        while candidate in names:
            candidate=f"{title} ({i})";i+=1
        item.name=candidate
        item.payload=payload
        item.clip_count=len(data["clips"])
        item.action_name=action_name
        item.bake_pending=False
        props.stitch_recipe_index=len(props.stitch_recipes)-1
    except Exception:
        props.stitch_recipes.remove(len(props.stitch_recipes)-1)
        raise
    return item

def backup_queue(context, label):
    import bpy
    return snapshot(context.scene.ai_keyframe_animator, context.scene, bpy.path.abspath, label)

def begin_bake_archive(props,scene,resolve):
    """A failed attempt can be retried without adding another identical backup.
    Never reuse a completed or manually saved historical record.
    """
    data=validate(capture(props,scene,resolve))
    payload=dumps(data)
    for i in range(len(props.stitch_recipes)-1,-1,-1):
        item=props.stitch_recipes[i]
        if getattr(item,"bake_pending",False) and not item.action_name and item.payload==payload:
            props.stitch_recipe_index=i
            return i
    item=snapshot(props,scene,resolve,"待生成 "+data["name"],force=True)
    item.bake_pending=True
    return len(props.stitch_recipes)-1

def finish_bake_archive(props,index,action_name):
    """Promote the pending record in place. Preserve its pre-bake recipe."""
    item=props.stitch_recipes[index]
    if not item.bake_pending or item.action_name:
        raise RuntimeError("本次待生成存档已发生变化")
    if not action_name:
        raise ValueError("成品动作名称不能为空")
    data=json.loads(item.payload)
    stem="已生成 "+(data.get("name") or "长动作")
    title=f"{stem} | {datetime.now():%Y-%m-%d %H:%M:%S}"
    names={rec.name for i,rec in enumerate(props.stitch_recipes) if i!=index}
    candidate=title
    suffix=2
    while candidate in names:
        candidate=f"{title} ({suffix})"
        suffix+=1
    old_name=item.name
    try:
        item.name=candidate
        item.action_name=action_name
        item.bake_pending=False
        props.stitch_recipe_index=index
    except Exception:
        item.name=old_name
        item.action_name=""
        item.bake_pending=True
        raise
    return item

def missing_paths(data):
    return [(i+1,it["filepath"]) for i,it in enumerate(data["clips"])
            if not it["filepath"] or not Path(it["filepath"]).is_file()]

def export_json(path,data):
    path=Path(path)
    data=validate(data)
    for entry in data["clips"]:
        if not entry["filepath"]:
            continue
        try:
            entry["relative_path"]=os.path.relpath(entry["filepath"],path.parent)
        except (OSError,ValueError):
            pass
    # Atomic write prevents truncating an existing recipe on disk.
    temp=None
    try:
        with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,
                                        prefix=".aistitch-",delete=False) as fp:
            temp=Path(fp.name)
            json.dump(data,fp,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(temp,path)
    finally:
        if temp and temp.exists():
            temp.unlink()

def import_json(path):
    path=Path(path)
    with path.open("r",encoding="utf-8-sig") as fp:
        return validate(json.load(fp),path.parent)

def bake_current_queue(context,target_arm,clips,**kwargs):
    """All single-actor callers share safe versioned baking and full settings."""
    import bpy
    from .motion_stitcher import stitch_motion_clips
    from .compat import get_fcurves_for_id
    props=context.scene.ai_keyframe_animator
    scene=context.scene
    data=validate(capture(props,scene,bpy.path.abspath))
    pending_index=begin_bake_archive(props,scene,bpy.path.abspath)
    absent=missing_paths(data)
    if absent:
        first="；".join(f"第{i}段: {p or '未填写路径'}" for i,p in absent[:3])
        raise RuntimeError(f"{len(absent)} 个动作文件找不到，修复队列路径后再拼接：{first}")
    ad=target_arm.animation_data_create()
    if getattr(ad,"use_tweak_mode",False):
        raise RuntimeError("请先退出 NLA 条带编辑模式，再生成独立长动作。")
    old=ad.action
    old_slot=getattr(ad,"action_slot",None)
    old_fake=old.use_fake_user if old else False
    old_frame=scene.frame_current
    old_start,old_end=scene.frame_start,scene.frame_end
    if old:
        old.use_fake_user=True
    try:
        # The engine detaches the old Action only after all clips have been sampled.
        kwargs.update(search_frames=int(props.stitch_search_frames),
                      adaptive_transition=bool(props.stitch_adaptive_transition),
                      foot_lock=bool(props.stitch_foot_lock),new_action=True,strict_clips=True)
        report=stitch_motion_clips(context=context,target_arm=target_arm,clips=clips,**kwargs)
        action=ad.action
        if action is None or action==old or not get_fcurves_for_id(target_arm):
            raise RuntimeError("未能生成独立成品 Action")
        action.name=f"拼接_{props.stitch_recipe_name or '长动作'}_{target_arm.name}_{datetime.now():%Y%m%d_%H%M%S}"
        action.use_fake_user=True
    except Exception:
        failed=ad.action
        if failed!=old:
            ad.action=old
            if old is not None and old_slot is not None:
                try:ad.action_slot=old_slot
                except Exception:pass
            if failed is not None:
                failed.use_fake_user=False
                if failed.users==0:
                    bpy.data.actions.remove(failed)
        if old is not None:
            old.use_fake_user=old_fake
        scene.frame_start,scene.frame_end=old_start,old_end
        scene.frame_set(old_frame)
        context.view_layer.update()
        raise
    try:
        finish_bake_archive(props,pending_index,action.name)
    except Exception as exc:
        report.warnings.append(f"动画已生成，但方案自动存档失败：{exc}")
    report.warnings.append("成品 Action："+action.name)
    if getattr(ad,"use_nla",False) and any(not track.mute for track in ad.nla_tracks):
        report.warnings.append("角色已有未静音的 NLA 条带，成品 Action 独立保存，但播放可能仍叠加已有条带。")
    return report

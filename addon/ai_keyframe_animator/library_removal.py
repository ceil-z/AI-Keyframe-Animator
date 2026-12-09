"""Recoverable library removal, with no permanent file deletion."""
import json
import os
import uuid
from pathlib import Path

RECYCLE_DIR = ".ai_motion_recycle"

def path_key(path):
    if not path:
        return ""
    return os.path.normcase(str(Path(path).expanduser().resolve()))

def excluded_paths(props):
    return {path_key(it.filepath) for it in props.library_removed if it.filepath}

def filter_entries(props, entries):
    excluded = excluded_paths(props)
    return [it for it in entries if path_key(it["filepath"]) not in excluded]

def reference_count(scenes, filepath, resolve=lambda p:p):
    """Check active queues, saved recipes and multi-actor bindings in open scenes."""
    key = path_key(filepath)
    count = 0
    def matches(path):
        return bool(path) and path_key(resolve(path)) == key
    for scene in scenes:
        p = getattr(scene, "ai_keyframe_animator", None)
        if p is None:
            continue
        for attr in ("stitch_clips", "multi_actor_slots"):
            count += sum(matches(it.filepath) for it in getattr(p, attr, []))
        for rec in getattr(p, "stitch_recipes", []):
            try:
                data = json.loads(rec.payload)
                clips = data["clips"]
                if not isinstance(clips, list):
                    raise ValueError("invalid clips")
                count += sum(matches(it["filepath"]) for it in clips)
            except Exception as exc:
                raise RuntimeError("存在无法读取的历史方案，为保护源文件，请仅移出列表。") from exc
    return count

def _supported(path):
    return path.suffix.lower() in {".fbx", ".bvh"} or path.name.lower().endswith(".hymotion.json")

def move_to_recycle(filepath):
    src = Path(filepath).resolve()
    if not _supported(src) or RECYCLE_DIR in src.parts or not src.is_file():
        raise ValueError("源文件不存在或不是受支持的动捕素材。")
    root = src.parent / RECYCLE_DIR
    if root.is_symlink():
        raise ValueError("回收站路径是符号链接，已停止移动。")
    root.mkdir(exist_ok=True)
    folder = root / uuid.uuid4().hex
    folder.mkdir()
    dst = folder / src.name
    meta = folder / "restore_info.json"
    try:
        # Recovery information survives even if the .blend was not saved.
        meta.write_text(json.dumps({"original": str(src), "recycled": str(dst)},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
        os.rename(src, dst)
    except Exception:
        if meta.exists():
            meta.unlink()
        try: folder.rmdir()
        except OSError: pass
        raise
    return str(dst)

def restore_file(filepath, recycled):
    src, dst = Path(recycled), Path(filepath)
    # Only files in a dedicated recovery subdirectory may be moved back.
    if src.parent.parent.name != RECYCLE_DIR or src.name != dst.name:
        raise ValueError("回收站路径无效。")
    if path_key(str(src.parent.parent.parent)) != path_key(str(dst.parent)):
        raise ValueError("原路径与回收站不匹配。")
    if dst.exists() or dst.is_symlink():
        raise FileExistsError("原位置已有同名文件，未覆盖。请先处理同名文件。")
    if not src.is_file():
        raise FileNotFoundError("回收站中的文件找不到，未删除恢复记录。")
    os.rename(src, dst)
    # Metadata cleanup is best effort; restoration itself has already succeeded.
    try:
        (src.parent / "restore_info.json").unlink(missing_ok=True)
        src.parent.rmdir()
    except OSError:
        pass

def remove_entry(props, filepath, mode, scenes=(), resolve=lambda p:p):
    """Remove precisely the requested library row, not its current selection."""
    key = path_key(filepath)
    index = next((i for i,it in enumerate(props.library_clips)
                  if path_key(it.filepath)==key), -1)
    if index < 0:
        raise ValueError("该素材已不在列表中，请重新选择。")
    if key in excluded_paths(props):
        raise ValueError("该素材已移除。")
    item = props.library_clips[index]
    if mode not in {"HIDE", "RECYCLE"}:
        raise ValueError("不支持的移除方式。")
    if mode == "RECYCLE":
        refs = reference_count(scenes,key,resolve)
        if refs:
            raise RuntimeError(f"该素材被当前工程中的队列/存档/多人槽位引用 {refs} 次。请选择仅移出列表。")
    rec = props.library_removed.add()
    original_path = str(Path(item.filepath).expanduser().resolve())
    rec.name, rec.filepath = item.name, original_path
    rec.size_kb, rec.priority = item.size_kb, item.priority
    rec.recycled_path = ""
    try:
        if mode == "RECYCLE":
            rec.recycled_path = move_to_recycle(original_path)
    except Exception:
        props.library_removed.remove(len(props.library_removed)-1)
        raise
    # Remove only matching rows; no queue or saved recipe is changed.
    for i in range(len(props.library_clips)-1,-1,-1):
        if path_key(props.library_clips[i].filepath)==key:
            props.library_clips.remove(i)
    props.library_active_index = max(0,min(index,len(props.library_clips)-1))
    props.library_removed_index = len(props.library_removed)-1
    return rec

def restore_entry(props,index):
    if not 0 <= index < len(props.library_removed):
        raise ValueError("请先选中一条已移除素材。")
    rec=props.library_removed[index]
    name, filepath, size, priority = rec.name,rec.filepath,rec.size_kb,rec.priority
    if rec.recycled_path:
        restore_file(filepath,rec.recycled_path)
    elif not Path(filepath).is_file():
        raise FileNotFoundError("原素材文件已不存在，未删除恢复记录。")
    key=path_key(filepath)
    idx=next((i for i,it in enumerate(props.library_clips) if path_key(it.filepath)==key),-1)
    if idx<0:
        item=props.library_clips.add()
        item.name,item.filepath,item.size_kb,item.priority=name,filepath,size,priority
        idx=len(props.library_clips)-1
    props.library_removed.remove(index)
    props.library_removed_index=max(0,min(index,len(props.library_removed)-1))
    props.library_active_index=idx
    props.stitch_library_search=""
    return name

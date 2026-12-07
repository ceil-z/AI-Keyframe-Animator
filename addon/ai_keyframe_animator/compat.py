"""Blender 3.6 - 5.x compatibility utilities.

Handles API differences across Blender versions, especially:
- Slotted Actions / ChannelBags introduced in Blender 4.4 and mandatory in Blender 5.0+
- Legacy `action.fcurves` in Blender 3.6 - 4.3
- Online access checks introduced in Blender 4.2
- Addon preferences lookup across Extension (`bl_ext.*`) and Legacy packaging
"""

from __future__ import annotations

from typing import List, Optional, Tuple
from urllib.parse import urlparse


def get_blender_version() -> Tuple[int, int, int]:
    """Return current Blender version tuple or (0, 0, 0) outside Blender."""
    try:
        import bpy
        return tuple(bpy.app.version)
    except Exception:
        return (0, 0, 0)


def is_local_url(url: str) -> bool:
    """Return True if URL targets loopback / localhost (Ollama, vLLM, LM Studio, etc.)."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def check_online_access_allowed(url: str) -> Tuple[bool, str]:
    """Check Blender 4.2+ `bpy.app.online_access` for remote endpoints.

    Localhost endpoints are always allowed so local LLM servers work offline.
    """
    if is_local_url(url):
        return True, ""
    try:
        import bpy
        if hasattr(bpy.app, "online_access") and not bpy.app.online_access:
            return (
                False,
                "Blender 当前未启用“允许在线访问”(Allow Online Access)。"
                "请在 编辑 → 偏好设置 → 系统 → 网络 中勾选“允许在线访问”，或改用本地模型接口。",
            )
    except Exception:
        pass
    return True, ""


def is_pose_bone_selected(pbone) -> bool:
    """Check whether a PoseBone is selected across Blender 3.6 - 5.x.

    Blender 5.0 moved pose-mode selection from `Bone.select` to `PoseBone.select`.
    """
    if hasattr(pbone, "select"):
        return bool(pbone.select)
    bone = getattr(pbone, "bone", None)
    if bone is not None and hasattr(bone, "select"):
        return bool(bone.select)
    return False


def get_action_channelbag(id_data):
    """Return the Blender 4.4+/5.0 ChannelBag bound to `id_data`'s active Action slot, or None."""
    anim_data = getattr(id_data, "animation_data", None)
    if not anim_data:
        return None
    action = getattr(anim_data, "action", None)
    if not action:
        return None

    # Only slotted actions (Blender 4.4+) have `layers`
    if not hasattr(action, "layers"):
        return None

    slot = getattr(anim_data, "action_slot", None)
    if slot is None:
        # Try finding a matching slot if action exists without active slot reference
        slots = getattr(action, "slots", None)
        if slots and len(slots) == 1:
            slot = slots[0]
        else:
            return None

    # Preferred official helper (Blender 4.4 / 4.5 / 5.0+)
    try:
        from bpy_extras import anim_utils
        if hasattr(anim_utils, "action_get_channelbag_for_slot"):
            cb = anim_utils.action_get_channelbag_for_slot(action, slot)
            if cb is not None:
                return cb
    except Exception:
        pass

    # Manual traversal fallback: layers -> strips -> channelbag(slot)
    try:
        for layer in action.layers:
            for strip in layer.strips:
                if hasattr(strip, "channelbag"):
                    cb = strip.channelbag(slot)
                    if cb is not None:
                        return cb
                elif hasattr(strip, "channelbags"):
                    for cb in strip.channelbags:
                        if getattr(cb, "slot", None) == slot or getattr(cb, "slot_handle", None) == getattr(slot, "handle", None):
                            return cb
    except Exception:
        pass

    return None


def get_fcurves_for_id(id_data) -> List:
    """Return a list of FCurves belonging to `id_data` across Blender 3.6 - 5.x."""
    anim_data = getattr(id_data, "animation_data", None)
    if not anim_data:
        return []
    action = getattr(anim_data, "action", None)
    if not action:
        return []

    # Blender 4.4+ / 5.0 Slotted Action API
    cb = get_action_channelbag(id_data)
    if cb is not None and hasattr(cb, "fcurves"):
        return list(cb.fcurves)

    # Blender 3.6 - 4.3 Legacy API (removed in 5.0)
    if hasattr(action, "fcurves"):
        return list(action.fcurves)

    return []


def find_fcurves(id_data, data_path: str, array_index: Optional[int] = None) -> List:
    """Find matching FCurves for `id_data` and `data_path` (optionally filtering by array_index)."""
    matches = []
    for fc in get_fcurves_for_id(id_data):
        if fc.data_path != data_path:
            continue
        if array_index is not None and fc.array_index != array_index:
            continue
        matches.append(fc)
    return matches


def remove_keyframes_in_range(
    id_data,
    frame_start: float,
    frame_end: float,
    data_paths: Optional[set] = None,
    eps: float = 1e-4,
) -> int:
    """Remove keyframe points within [frame_start, frame_end] on matching FCurves.

    Returns the number of keyframe points removed.
    """
    removed = 0
    for fc in get_fcurves_for_id(id_data):
        if data_paths is not None and fc.data_path not in data_paths:
            continue
        kps = fc.keyframe_points
        indices_to_remove = [
            i for i, kp in enumerate(kps)
            if (frame_start - eps) <= kp.co[0] <= (frame_end + eps)
        ]
        if not indices_to_remove:
            continue
        for idx in reversed(indices_to_remove):
            try:
                kps.remove(kps[idx], fast=True)
            except TypeError:
                kps.remove(kps[idx])
            removed += 1
        try:
            fc.update()
        except Exception:
            pass
    return removed


def ensure_cycles_modifier(fcurve, enabled: bool) -> None:
    """Add or remove a CYCLES F-Curve modifier cleanly."""
    existing = [m for m in fcurve.modifiers if m.type == "CYCLES"]
    if enabled:
        if not existing:
            mod = fcurve.modifiers.new(type="CYCLES")
            mod.mode_before = "NONE"
            mod.mode_after = "REPEAT"
    else:
        for mod in existing:
            fcurve.modifiers.remove(mod)


def tag_animation_areas_redraw(context=None) -> None:
    """Request UI redraw for 3D View, Dope Sheet, Timeline, and Graph Editor."""
    try:
        import bpy
        wm = context.window_manager if (context and getattr(context, "window_manager", None)) else bpy.context.window_manager
        if not wm:
            return
        for window in wm.windows:
            screen = window.screen
            if not screen:
                continue
            for area in screen.areas:
                if area.type in {"VIEW_3D", "DOPESHEET_EDITOR", "GRAPH_EDITOR", "NLA_EDITOR", "TIMELINE"}:
                    area.tag_redraw()
    except Exception:
        pass

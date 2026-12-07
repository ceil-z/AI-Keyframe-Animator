"""Maps validated Pure-Skeletal AI animation plans onto Blender Armature keyframes (v3.0).

Supports ONLY skeletal animation tracks:
- `humanoid_pose`: Full-body biomechanical humanoid solver (T-pose removal, floor grounding, hand gestures)
- `pose_bone`: Direct PoseBone world/local keyframing (non-humanoid rigs or isolated bone edits)
- `bone_layer_refine`: Non-destructive additive layer refinement on top of existing HY-Motion / FlowHMR mocap
- Full Blender 3.6 - 5.x compatibility via `compat.py`
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .compat import (
    ensure_cycles_modifier,
    find_fcurves,
    remove_keyframes_in_range,
    tag_animation_areas_redraw,
)
from .humanoid_rig import apply_humanoid_pose_track
from .motion_repair import apply_bone_layer_refinement


EASING_INTERPOLATIONS = {
    "SINE",
    "QUAD",
    "CUBIC",
    "QUART",
    "QUINT",
    "EXPO",
    "CIRC",
    "BACK",
    "BOUNCE",
    "ELASTIC",
}

_IK_BONE_RE = re.compile(r"(^|[._:\-\s])(ik|pole|target|ctrl_foot|ctrl_hand)([._:\-\s]|$)", re.IGNORECASE)


@dataclass
class ApplyReport:
    tracks_applied: int = 0
    keyframes_inserted: int = 0
    keyframes_removed: int = 0
    warnings: List[str] = field(default_factory=list)
    summary: str = ""


def _is_ik_control_bone(pbone) -> bool:
    if _IK_BONE_RE.search(pbone.name):
        return True
    for con in getattr(pbone, "constraints", []):
        if con.type == "IK" and not getattr(con, "mute", False):
            return True
    return False


def _sanitize_scale_vec(vec):
    from mathutils import Vector

    out = []
    for c in vec:
        v = float(c)
        if abs(v) < 1e-4:
            v = 1e-4 if v >= 0.0 else -1e-4
        out.append(v)
    return Vector(out)


def _get_target_base_quaternion(target):
    from mathutils import Quaternion

    mode = target.rotation_mode
    if mode == "QUATERNION":
        return target.rotation_quaternion.copy().normalized()
    if mode == "AXIS_ANGLE":
        aa = target.rotation_axis_angle
        return Quaternion((aa[1], aa[2], aa[3]), aa[0]).normalized()
    return target.rotation_euler.to_quaternion().normalized()


def _expand_large_quaternion_rotations(
    keyframes: List[Dict[str, Any]],
    rot_mode: str,
) -> List[Dict[str, Any]]:
    """Auto-subdivide >110 deg Euler rotation steps on QUATERNION bones so 180/360/720 spins never collapse."""
    if rot_mode != "QUATERNION" or len(keyframes) < 2:
        return keyframes

    expanded: List[Dict[str, Any]] = []
    prev_rot_key: Optional[str] = None
    prev_rot_vec: Optional[List[float]] = None
    prev_frame: Optional[float] = None
    prev_interp: str = "BEZIER"

    for kf in keyframes:
        rot_key = (
            "rotation_world_deg"
            if "rotation_world_deg" in kf
            else ("rotation_deg" if "rotation_deg" in kf else None)
        )
        curr_frame = float(kf["frame"])

        if (
            rot_key is not None
            and rot_key == prev_rot_key
            and prev_rot_vec is not None
            and prev_frame is not None
            and curr_frame > prev_frame + 1.0
        ):
            curr_vec = [float(v) for v in kf[rot_key]]
            diffs = [curr_vec[i] - prev_rot_vec[i] for i in range(3)]
            max_diff = max(abs(d) for d in diffs)
            if max_diff > 110.0:
                steps = max(2, int(math.ceil(max_diff / 85.0)))
                for k in range(1, steps):
                    t = k / float(steps)
                    sub_frame = round(prev_frame + t * (curr_frame - prev_frame), 2)
                    sub_vec = [round(prev_rot_vec[i] + t * diffs[i], 3) for i in range(3)]
                    expanded.append(
                        {
                            "frame": sub_frame,
                            rot_key: sub_vec,
                            "interpolation": prev_interp if prev_interp in {"LINEAR", "BEZIER"} else "BEZIER",
                            "easing": "AUTO",
                            "handle_type": "AUTO_CLAMPED",
                        }
                    )

        expanded.append(kf)
        if rot_key is not None:
            prev_rot_key = rot_key
            prev_rot_vec = [float(v) for v in kf[rot_key]]
            prev_frame = curr_frame
            prev_interp = kf.get("interpolation", "BEZIER")

    return expanded


def _apply_fcurve_styling(
    id_data,
    data_path: str,
    frame_styles: List[Tuple[float, str, str, str]],
    cyclic: bool,
    clear_cycles_if_false: bool = False,
) -> None:
    """Apply interpolation, easing, Bezier handle types, and cycles modifier to matching FCurves."""
    fcurves = find_fcurves(id_data, data_path)
    if not fcurves:
        return
    for fc in fcurves:
        for frame, interp, easing, handle_type in frame_styles:
            for kp in fc.keyframe_points:
                if abs(kp.co[0] - frame) < 1e-3:
                    try:
                        kp.interpolation = interp
                    except Exception:
                        kp.interpolation = "BEZIER"
                    if interp in EASING_INTERPOLATIONS:
                        try:
                            kp.easing = easing
                        except Exception:
                            pass
                    if interp == "BEZIER":
                        try:
                            kp.handle_left_type = handle_type
                            kp.handle_right_type = handle_type
                        except Exception:
                            pass
                    break
        if cyclic:
            ensure_cycles_modifier(fc, True)
        elif clear_cycles_if_false:
            ensure_cycles_modifier(fc, False)
        try:
            fc.update()
        except Exception:
            pass


def _compute_transform_rotation(
    target,
    kf: Dict[str, Any],
    mode: str,
    base_quat,
    base_euler,
    prev_quat,
    prev_euler,
    space_world_rot_3x3=None,
) -> Tuple[Optional[str], Any, Any, Any]:
    from mathutils import Euler, Quaternion

    rot_mode = target.rotation_mode
    has_quat = "rotation_quaternion" in kf
    has_world_deg = "rotation_world_deg" in kf and space_world_rot_3x3 is not None
    has_local_deg = "rotation_deg" in kf

    if not (has_quat or has_world_deg or has_local_deg):
        return None, None, prev_quat, prev_euler

    if has_world_deg:
        wx, wy, wz = [math.radians(v) for v in kf["rotation_world_deg"]]
        r_world = Euler((wx, wy, wz), "XYZ").to_matrix()
        r_space = space_world_rot_3x3
        if mode == "delta":
            r_local_delta = r_space.transposed() @ r_world @ r_space
            final_mat = r_local_delta @ base_quat.to_matrix()
        else:
            final_mat = r_space.transposed() @ r_world
        final_q = final_mat.to_quaternion().normalized()
        direct_euler = None

    elif has_quat:
        q_in = Quaternion(kf["rotation_quaternion"]).normalized()
        final_q = (base_quat @ q_in).normalized() if mode == "delta" else q_in
        direct_euler = None

    else:
        rx, ry, rz = [math.radians(v) for v in kf["rotation_deg"]]
        if rot_mode == "XYZ":
            if mode == "delta":
                direct_euler = Euler((base_euler.x + rx, base_euler.y + ry, base_euler.z + rz), "XYZ")
            else:
                direct_euler = Euler((rx, ry, rz), "XYZ")
            final_q = direct_euler.to_quaternion().normalized()
        else:
            q_in = Euler((rx, ry, rz), "XYZ").to_quaternion()
            final_q = (base_quat @ q_in).normalized() if mode == "delta" else q_in.normalized()
            direct_euler = None

    if prev_quat is not None:
        final_q.make_compatible(prev_quat)
    new_prev_quat = final_q.copy()

    if rot_mode == "QUATERNION":
        return "rotation_quaternion", final_q, new_prev_quat, prev_euler

    if rot_mode == "AXIS_ANGLE":
        axis, angle = final_q.to_axis_angle()
        return "rotation_axis_angle", (angle, axis.x, axis.y, axis.z), new_prev_quat, prev_euler

    if direct_euler is not None and rot_mode == "XYZ":
        final_eul = direct_euler
    else:
        final_eul = final_q.to_euler(rot_mode, prev_euler) if prev_euler is not None else final_q.to_euler(rot_mode)
    return "rotation_euler", final_eul, new_prev_quat, final_eul.copy()


def _insert_vec3_respecting_locks(target, attr: str, values, locks, frame: float) -> int:
    current = getattr(target, attr)
    if not any(bool(x) for x in locks):
        setattr(target, attr, values)
        target.keyframe_insert(data_path=attr, frame=frame)
        return 1

    inserted = 0
    for idx in range(3):
        if not locks[idx]:
            current[idx] = values[idx]
            target.keyframe_insert(data_path=attr, index=idx, frame=frame)
            inserted += 1
    return inserted


def _apply_pose_bone_track(
    track: Dict[str, Any],
    obj,
    pbone,
    apply_mode: str,
    frame_start: int,
    frame_end: int,
    frame_shift: float,
    base_snapshot: Dict[str, Any],
    protect_fk_bones: bool,
    report: ApplyReport,
) -> None:
    from mathutils import Vector

    mode = track["mode"]
    cyclic = track["cyclic"]
    keyframes = _expand_large_quaternion_rotations(track["keyframes"], pbone.rotation_mode)

    base_loc: Vector = base_snapshot["location"]
    base_scale: Vector = base_snapshot["scale"]
    base_quat = base_snapshot["quat"]
    base_euler = base_snapshot["euler"]
    space_world_3x3 = base_snapshot.get("space_world_3x3")
    space_world_rot_3x3 = base_snapshot.get("space_world_rot_3x3")

    bone_connected = bool(pbone.bone.use_connect)
    block_fk_loc = bool(
        protect_fk_bones
        and not bone_connected
        and pbone.parent is not None
        and not _is_ik_control_bone(pbone)
    )
    loc_locks = tuple(bool(x) for x in pbone.lock_location)
    rot_locks = tuple(bool(x) for x in pbone.lock_rotation)
    scl_locks = tuple(bool(x) for x in pbone.lock_scale)

    prefix = f"{pbone.path_from_id()}."
    touched_paths: Set[str] = set()
    rot_attr_name = (
        "rotation_quaternion"
        if pbone.rotation_mode == "QUATERNION"
        else ("rotation_axis_angle" if pbone.rotation_mode == "AXIS_ANGLE" else "rotation_euler")
    )

    for kf in keyframes:
        if ("location" in kf or "location_world_delta" in kf) and not bone_connected and not block_fk_loc:
            touched_paths.add(f"{prefix}location")
        if any(k in kf for k in ("rotation_deg", "rotation_world_deg", "rotation_quaternion")):
            touched_paths.add(f"{prefix}{rot_attr_name}")
        if "scale" in kf:
            touched_paths.add(f"{prefix}scale")

    if apply_mode == "OVERWRITE_RANGE" and touched_paths:
        report.keyframes_removed += remove_keyframes_in_range(
            obj, frame_start, frame_end, data_paths=touched_paths
        )

    prev_quat = base_quat.copy()
    prev_euler = base_euler.copy() if base_euler is not None else None
    styles_by_path: Dict[str, List[Tuple[float, str, str, str]]] = {}
    warned_connected = False
    warned_fk_loc = False
    warned_rot_locked = False

    for kf in keyframes:
        frame = float(kf["frame"]) + frame_shift
        style = (frame, kf["interpolation"], kf["easing"], kf["handle_type"])

        if "location" in kf or "location_world_delta" in kf:
            if bone_connected:
                if not warned_connected:
                    report.warnings.append(
                        f"骨骼 `{obj.name}:{pbone.name}` 为连接骨骼(connected=True)，已自动忽略位移通道。"
                    )
                    warned_connected = True
            elif block_fk_loc:
                if not warned_fk_loc:
                    report.warnings.append(
                        f"FK 防脱臼保护：已自动拦截子骨骼 `{obj.name}:{pbone.name}` 的位移（仅保留旋转）。"
                    )
                    warned_fk_loc = True
            else:
                if "location_world_delta" in kf and space_world_3x3 is not None:
                    dv_world = Vector(kf["location_world_delta"])
                    try:
                        dv_local = space_world_3x3.inverted() @ dv_world
                    except Exception:
                        dv_local = dv_world
                    final_loc = base_loc + dv_local
                else:
                    loc_in = Vector(kf["location"])
                    final_loc = (base_loc + loc_in) if mode == "delta" else loc_in

                inserted = _insert_vec3_respecting_locks(pbone, "location", final_loc, loc_locks, frame)
                if inserted:
                    report.keyframes_inserted += 1
                    styles_by_path.setdefault(f"{prefix}location", []).append(style)

        if any(k in kf for k in ("rotation_deg", "rotation_world_deg", "rotation_quaternion")):
            if all(rot_locks):
                if not warned_rot_locked:
                    report.warnings.append(f"`{obj.name}:{pbone.name}` 旋转通道已全部锁定，已跳过旋转。")
                    warned_rot_locked = True
            else:
                attr, val, prev_quat, prev_euler = _compute_transform_rotation(
                    target=pbone,
                    kf=kf,
                    mode=mode,
                    base_quat=base_quat,
                    base_euler=base_euler,
                    prev_quat=prev_quat,
                    prev_euler=prev_euler,
                    space_world_rot_3x3=space_world_rot_3x3,
                )
                if attr is not None:
                    if attr == "rotation_euler":
                        inserted = _insert_vec3_respecting_locks(pbone, attr, val, rot_locks, frame)
                    else:
                        setattr(pbone, attr, val)
                        pbone.keyframe_insert(data_path=attr, frame=frame)
                        inserted = 1
                    if inserted:
                        report.keyframes_inserted += 1
                        styles_by_path.setdefault(f"{prefix}{attr}", []).append(style)

        if "scale" in kf:
            scl_in = _sanitize_scale_vec(kf["scale"])
            final_scl = (
                _sanitize_scale_vec(
                    (base_scale.x * scl_in.x, base_scale.y * scl_in.y, base_scale.z * scl_in.z)
                )
                if mode == "delta"
                else scl_in
            )
            inserted = _insert_vec3_respecting_locks(pbone, "scale", final_scl, scl_locks, frame)
            if inserted:
                report.keyframes_inserted += 1
                styles_by_path.setdefault(f"{prefix}scale", []).append(style)

    for dp, st_list in styles_by_path.items():
        _apply_fcurve_styling(
            obj,
            dp,
            st_list,
            cyclic=cyclic,
            clear_cycles_if_false=(apply_mode == "OVERWRITE_RANGE"),
        )
    report.tracks_applied += 1


def _snapshot_targets(tracks: List[Dict[str, Any]], bpy_data) -> Dict[Tuple, Dict[str, Any]]:
    snapshots: Dict[Tuple, Dict[str, Any]] = {}
    for tr in tracks:
        ttype = tr["target_type"]
        if ttype != "pose_bone":
            continue
        obj_name = tr["object_name"]
        bone_name = tr.get("bone_name", "")
        key = (ttype, obj_name, bone_name)
        if key in snapshots:
            continue

        obj = bpy_data.objects.get(obj_name)
        if obj is None or obj.type != "ARMATURE" or not obj.pose:
            continue
        pbone = obj.pose.bones.get(bone_name)
        if pbone is None:
            continue
        try:
            m_space_no_basis = pbone.matrix @ pbone.matrix_basis.inverted()
        except Exception:
            m_space_no_basis = pbone.bone.matrix_local
        space_world_3x3 = (obj.matrix_world @ m_space_no_basis).to_3x3()
        space_world_rot_3x3 = space_world_3x3.to_quaternion().to_matrix()
        snapshots[key] = {
            "location": pbone.location.copy(),
            "scale": pbone.scale.copy(),
            "quat": _get_target_base_quaternion(pbone),
            "euler": pbone.rotation_euler.copy()
            if pbone.rotation_mode not in {"QUATERNION", "AXIS_ANGLE"}
            else _get_target_base_quaternion(pbone).to_euler("XYZ"),
            "space_world_3x3": space_world_3x3,
            "space_world_rot_3x3": space_world_rot_3x3,
        }
    return snapshots


def apply_animation_plan(
    context,
    plan: Dict[str, Any],
    apply_mode: str = "OVERWRITE_RANGE",
    frame_start: int = 1,
    frame_end: int = 48,
    jump_to_start: bool = False,
    protect_fk_bones: bool = True,
    enable_hand_gestures: bool = True,
    body_mask: str = "AUTO",
    fade_frames: int = 8,
) -> ApplyReport:
    """Apply a validated Pure-Skeletal animation or detail-refinement plan to Blender."""
    import bpy

    report = ApplyReport(summary=str(plan.get("summary", "")))
    tracks = plan.get("tracks", [])
    if not tracks:
        report.warnings.append("动画方案中没有任何骨骼轨道。")
        return report

    scene = context.scene
    original_frame = scene.frame_current

    frame_shift = 0.0
    if apply_mode == "APPEND":
        all_frames = [float(kf["frame"]) for tr in tracks for kf in tr.get("keyframes", [])]
        if all_frames:
            min_f = min(all_frames)
            if min_f < frame_start - 1e-3:
                frame_shift = float(frame_start) - min_f

    snapshots = _snapshot_targets(tracks, bpy.data)
    selected_pbones = list(getattr(context, "selected_pose_bones", []) or []) if getattr(context, "mode", "") == "POSE" else None

    for tr in tracks:
        ttype = tr["target_type"]
        obj_name = tr["object_name"]
        bone_name = tr.get("bone_name", "")

        obj = bpy.data.objects.get(obj_name)
        if obj is None or obj.type != "ARMATURE" or not obj.pose:
            report.warnings.append(f"场景中未找到有效骨架 `{obj_name}`（当前为纯骨骼专版），已跳过。")
            continue

        if ttype == "bone_layer_refine":
            rep = apply_bone_layer_refinement(
                context=context,
                arm_obj=obj,
                track=tr,
                frame_start=int(frame_start),
                frame_end=int(frame_end),
                body_mask=body_mask,
                fade_frames=int(fade_frames),
                enable_hand_gestures=enable_hand_gestures,
                selected_pose_bones=selected_pbones,
            )
            report.tracks_applied += 1
            report.keyframes_inserted += rep.frames_modified * max(1, rep.bones_modified)
            report.warnings.extend(rep.warnings)
            if not report.summary:
                report.summary = rep.summary
        elif ttype == "humanoid_pose":
            apply_humanoid_pose_track(
                context=context,
                armature_obj=obj,
                track=tr,
                apply_mode=apply_mode,
                frame_start=frame_start,
                frame_end=frame_end,
                frame_shift=frame_shift,
                apply_fcurve_styling_fn=_apply_fcurve_styling,
                report=report,
                enable_hand_gestures=enable_hand_gestures,
            )
        elif ttype == "pose_bone":
            pbone = obj.pose.bones.get(bone_name)
            if pbone is None:
                report.warnings.append(f"骨架 `{obj_name}` 中未找到骨骼 `{bone_name}`，已跳过。")
                continue
            base_snap = snapshots.get((ttype, obj_name, bone_name), {})
            _apply_pose_bone_track(
                tr, obj, pbone, apply_mode, frame_start, frame_end, frame_shift, base_snap, protect_fk_bones, report
            )
        else:
            report.warnings.append(f"跳过非骨骼轨道 `{ttype}`（当前为纯骨骼专版）。")

    try:
        scene.frame_set(int(frame_start) if jump_to_start else int(original_frame))
    except Exception:
        pass

    tag_animation_areas_redraw(context)
    return report

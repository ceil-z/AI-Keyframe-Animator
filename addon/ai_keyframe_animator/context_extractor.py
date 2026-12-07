"""Pure-Skeletal Blender Armature & PoseBone context extractor (v3.0).

Strictly focused on character rigs (Armatures & PoseBones):
- Automatically ignores Cameras, Lights, Shape Keys, Empties, and non-rig Objects.
- Smart UX: if the user clicks a skinned Mesh (e.g. a character body mesh), automatically
  resolves its bound Armature so you never get an error for forgetting to click the skeleton!
- Extracts compact humanoid rig info, live pose bone summaries, constraints, locks, and
  existing skeletal keyframes inside the target frame range.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .compat import get_fcurves_for_id, is_pose_bone_selected
from .humanoid_rig import detect_humanoid_rig


_FINGER_BONE_RE = re.compile(
    r"(thumb|index|middle|ring|pinky|little|finger|metacarpal|carpal)",
    re.IGNORECASE,
)
_END_BONE_RE = re.compile(r"(_end|_nub|_tip|top_end|toe_end|leaf)$", re.IGNORECASE)
_IK_BONE_RE = re.compile(r"(^|[._:\-\s])(ik|pole|target|ctrl_foot|ctrl_hand)([._:\-\s]|$)", re.IGNORECASE)


def _round_float(val: float, digits: int = 4) -> float:
    r = round(float(val), digits)
    return 0.0 if r == -0.0 else r


def _round_vec(vec: Sequence[float], digits: int = 4) -> List[float]:
    return [_round_float(v, digits) for v in vec]


def _describe_world_axis(vec: Sequence[float]) -> str:
    """Convert a 3D unit vector in Blender World Space into a readable direction hint."""
    labels = [
        (0, "+X(Right)", "-X(Left)"),
        (1, "+Y(Back)", "-Y(Front)"),
        (2, "+Z(Up)", "-Z(Down)"),
    ]
    parts = []
    ordered = sorted(labels, key=lambda item: abs(vec[item[0]]), reverse=True)
    for idx, pos_lbl, neg_lbl in ordered:
        v = float(vec[idx])
        if abs(v) >= 0.35:
            parts.append(pos_lbl if v >= 0 else neg_lbl)
    if not parts:
        idx, pos_lbl, neg_lbl = ordered[0]
        parts.append(pos_lbl if vec[idx] >= 0 else neg_lbl)
    return "/".join(parts[:2])


def _rotation_to_euler_deg(target) -> List[float]:
    """Read an Object or PoseBone's current local rotation as XYZ Euler degrees."""
    mode = getattr(target, "rotation_mode", "XYZ")
    if mode == "QUATERNION":
        eul = target.rotation_quaternion.to_euler("XYZ")
    elif mode == "AXIS_ANGLE":
        from mathutils import Quaternion

        aa = target.rotation_axis_angle
        q = Quaternion((aa[1], aa[2], aa[3]), aa[0])
        eul = q.to_euler("XYZ")
    else:
        eul = target.rotation_euler.to_matrix().to_euler("XYZ")
    return [_round_float(math.degrees(c), 2) for c in (eul.x, eul.y, eul.z)]


def _extract_locks(target) -> Dict[str, List[bool]]:
    """Extract locked transform channels if any are locked."""
    locks: Dict[str, Any] = {}
    loc_lock = [bool(x) for x in getattr(target, "lock_location", (False, False, False))]
    if any(loc_lock):
        locks["location"] = loc_lock
    rot_lock = [bool(x) for x in getattr(target, "lock_rotation", (False, False, False))]
    if any(rot_lock):
        locks["rotation"] = rot_lock
    if getattr(target, "lock_rotation_w", False):
        locks["rotation_w"] = True
    scl_lock = [bool(x) for x in getattr(target, "lock_scale", (False, False, False))]
    if any(scl_lock):
        locks["scale"] = scl_lock
    return locks


def _extract_constraints(pbone) -> List[Dict[str, Any]]:
    """Extract compact, animation-relevant constraint metadata from a PoseBone."""
    result: List[Dict[str, Any]] = []
    for con in getattr(pbone, "constraints", []):
        if getattr(con, "mute", False) or getattr(con, "influence", 1.0) <= 1e-4:
            continue
        info: Dict[str, Any] = {
            "type": con.type,
            "name": con.name,
            "influence": _round_float(getattr(con, "influence", 1.0), 3),
        }
        if con.type == "LIMIT_ROTATION":
            limits: Dict[str, List[float]] = {}
            if con.use_limit_x:
                limits["x_deg"] = [_round_float(math.degrees(con.min_x), 1), _round_float(math.degrees(con.max_x), 1)]
            if con.use_limit_y:
                limits["y_deg"] = [_round_float(math.degrees(con.min_y), 1), _round_float(math.degrees(con.max_y), 1)]
            if con.use_limit_z:
                limits["z_deg"] = [_round_float(math.degrees(con.min_z), 1), _round_float(math.degrees(con.max_z), 1)]
            if limits:
                info["limits"] = limits
                info["owner_space"] = getattr(con, "owner_space", "LOCAL")
        elif con.type == "IK":
            info["chain_count"] = int(getattr(con, "chain_count", 0))
            if getattr(con, "target", None):
                info["target"] = con.target.name
            if getattr(con, "subtarget", ""):
                info["subtarget"] = con.subtarget
        result.append(info)
    return result


def _is_minor_bone(pbone, deforming_vgroups: Optional[Set[str]] = None) -> Tuple[bool, int]:
    """Classify bone importance for smart filtering & prioritization."""
    name = pbone.name
    if _END_BONE_RE.search(name):
        return True, 2
    if _FINGER_BONE_RE.search(name):
        return True, 1
    if (
        deforming_vgroups is not None
        and len(pbone.children) == 0
        and pbone.parent is not None
        and name not in deforming_vgroups
        and not _IK_BONE_RE.search(name)
        and not getattr(pbone, "constraints", None)
    ):
        return True, 2
    return False, 0


def _collect_armature_vgroup_names(armature_obj) -> Optional[Set[str]]:
    try:
        import bpy
    except Exception:
        return None
    vgroups: Set[str] = set()
    found_mesh = False
    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue
        bound = obj.parent == armature_obj
        if not bound:
            for mod in getattr(obj, "modifiers", []):
                if mod.type == "ARMATURE" and mod.object == armature_obj:
                    bound = True
                    break
        if bound:
            found_mesh = True
            for vg in obj.vertex_groups:
                vgroups.add(vg.name)
    return vgroups if vgroups else None


def resolve_armature_from_object(obj) -> Optional[Any]:
    """Return `obj` if it is an ARMATURE, or its bound Armature if `obj` is a skinned Mesh."""
    if obj is None:
        return None
    if getattr(obj, "type", "") == "ARMATURE":
        return obj
    if getattr(obj, "type", "") == "MESH":
        for mod in getattr(obj, "modifiers", []):
            if mod.type == "ARMATURE" and getattr(mod, "object", None) is not None:
                if mod.object.type == "ARMATURE":
                    return mod.object
        if getattr(obj, "parent", None) is not None and obj.parent.type == "ARMATURE":
            return obj.parent
    return None


def _compute_rig_orientation_hint(armature_obj) -> Optional[str]:
    if not armature_obj.pose or not armature_obj.pose.bones:
        return None

    arm_w = armature_obj.matrix_world
    left_arm_pos = None
    right_arm_pos = None
    foot_fwd_vec = None

    for pb in armature_obj.pose.bones:
        lname = pb.name.lower()
        if left_arm_pos is None and any(k in lname for k in ("leftarm", "upperarm.l", "upper_arm.l", "arm_l", "left_arm")):
            left_arm_pos = arm_w @ pb.tail
        elif right_arm_pos is None and any(k in lname for k in ("rightarm", "upperarm.r", "upper_arm.r", "arm_r", "right_arm")):
            right_arm_pos = arm_w @ pb.tail
        elif foot_fwd_vec is None and ("toebase" in lname or "foot" in lname) and "end" not in lname:
            vec = (arm_w @ pb.tail) - (arm_w @ pb.head)
            vec.z = 0.0
            if vec.length > 1e-3:
                foot_fwd_vec = vec.normalized()

    hints = []
    if foot_fwd_vec is not None:
        hints.append(f"Character faces ~World{_describe_world_axis(foot_fwd_vec)}")
    if left_arm_pos is not None and right_arm_pos is not None:
        lr_vec = (left_arm_pos - right_arm_pos).normalized()
        hints.append(f"Character Left side is toward World{_describe_world_axis(lr_vec)}")
    return "; ".join(hints) if hints else None


def _extract_pose_bone(armature_obj, pbone) -> Dict[str, Any]:
    """Extract compact geometric metadata for a single PoseBone."""
    arm_w = armature_obj.matrix_world
    head_w = arm_w @ pbone.head
    tail_w = arm_w @ pbone.tail
    bone_dir = tail_w - head_w
    length_w = bone_dir.length
    pose_rot_w = (arm_w @ pbone.matrix).to_3x3().to_quaternion().to_matrix()
    ax_x = _round_vec(pose_rot_w.col[0], 3)
    ax_y = _round_vec(pose_rot_w.col[1], 3)
    ax_z = _round_vec(pose_rot_w.col[2], 3)

    is_root = pbone.parent is None
    is_ik = bool(_IK_BONE_RE.search(pbone.name)) or any(
        c.type == "IK" and not getattr(c, "mute", False) for c in getattr(pbone, "constraints", [])
    )

    info: Dict[str, Any] = {
        "name": pbone.name,
        "parent": pbone.parent.name if pbone.parent else None,
        "is_root": is_root,
        "is_ik_target": is_ik,
        "connected": bool(pbone.bone.use_connect),
        "rotation_mode": pbone.rotation_mode,
        "length_world": _round_float(length_w, 4),
        "head_world": _round_vec(head_w, 3),
        "rotation_deg": _rotation_to_euler_deg(pbone),
        "axis_hint": f"X:{_describe_world_axis(ax_x)} Y:{_describe_world_axis(ax_y)} Z:{_describe_world_axis(ax_z)}",
    }
    if is_root or is_ik:
        info["location"] = _round_vec(pbone.location, 4)

    locks = _extract_locks(pbone)
    if locks:
        info["locks"] = locks

    constraints = _extract_constraints(pbone)
    if constraints:
        info["constraints"] = constraints

    return info


def _extract_existing_bone_keyframes(
    armature_obj,
    frame_start: int,
    frame_end: int,
    allowed_bone_names: Optional[Set[str]] = None,
    max_bones: int = 24,
) -> Dict[str, Any]:
    """Return compact summary of existing skeletal animation inside `[frame_start, frame_end]`."""
    fcurves = get_fcurves_for_id(armature_obj)
    if not fcurves:
        return {}

    bone_frame_counts: Dict[str, int] = {}
    min_f = float("inf")
    max_f = float("-inf")

    for fc in fcurves:
        dp = fc.data_path
        if not dp.startswith('pose.bones["'):
            continue
        end_q = dp.find('"]', 12)
        if end_q < 0:
            continue
        bname = dp[12:end_q]
        if allowed_bone_names is not None and bname not in allowed_bone_names:
            continue
        cnt = 0
        for kp in fc.keyframe_points:
            fr = float(kp.co[0])
            if frame_start - 0.5 <= fr <= frame_end + 0.5:
                cnt += 1
                if fr < min_f:
                    min_f = fr
                if fr > max_f:
                    max_f = fr
        if cnt > 0:
            bone_frame_counts[bname] = max(bone_frame_counts.get(bname, 0), cnt)

    if not bone_frame_counts:
        return {}

    top_bones = sorted(bone_frame_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max_bones]
    return {
        "has_existing_mocap": True,
        "animated_bone_count": len(bone_frame_counts),
        "range_in_window": [round(min_f, 1), round(max_f, 1)],
        "sample_key_counts": {k: v for k, v in top_bones},
    }


def _select_armature_bones_smart(
    armature_obj,
    max_bones: int,
    skip_minor_bones: bool,
) -> List:
    if not armature_obj.pose:
        return []
    all_pbones = list(armature_obj.pose.bones)
    vgroups = _collect_armature_vgroup_names(armature_obj)
    tiered: List[Tuple[int, int, Any]] = []
    for idx, pb in enumerate(all_pbones):
        is_minor, tier = _is_minor_bone(pb, deforming_vgroups=vgroups)
        if skip_minor_bones and is_minor:
            continue
        tiered.append((tier, idx, pb))

    if not tiered:
        tiered = [(0, idx, pb) for idx, pb in enumerate(all_pbones)]

    tiered.sort(key=lambda item: (item[0], item[1]))
    chosen = [item[2] for item in tiered[:max_bones]]
    order_map = {pb.name: i for i, pb in enumerate(all_pbones)}
    chosen.sort(key=lambda pb: order_map.get(pb.name, 0))
    return chosen


def _collect_target_objects_and_bones(
    context,
    include_armature_bones_in_object_mode: bool = True,
    max_bones_per_armature: int = 80,
    skip_minor_bones: bool = True,
) -> Tuple[List, Dict[str, List]]:
    """Collect ONLY target Armatures and their relevant PoseBones (auto-resolving skinned Meshes)."""
    mode = getattr(context, "mode", "OBJECT")
    selected_objects = list(getattr(context, "selected_objects", []) or [])
    active_obj = getattr(context, "active_object", None)

    armatures: List[Any] = []
    bones_by_armature: Dict[str, List] = {}

    if mode == "POSE":
        selected_pbones = list(getattr(context, "selected_pose_bones", []) or [])
        if selected_pbones:
            for pbone in selected_pbones:
                arm_obj = pbone.id_data
                if arm_obj is not None and arm_obj.type == "ARMATURE":
                    bones_by_armature.setdefault(arm_obj.name, []).append(pbone)
                    if arm_obj not in armatures:
                        armatures.append(arm_obj)
        else:
            arm_obj = resolve_armature_from_object(active_obj)
            if arm_obj is not None and arm_obj.pose:
                armatures.append(arm_obj)
                bones_by_armature[arm_obj.name] = _select_armature_bones_smart(
                    arm_obj, max_bones=max_bones_per_armature, skip_minor_bones=skip_minor_bones
                )
    else:
        candidates = list(selected_objects)
        if active_obj is not None and active_obj not in candidates:
            candidates.insert(0, active_obj)
        for obj in candidates:
            arm_obj = resolve_armature_from_object(obj)
            if arm_obj is not None and arm_obj.pose and arm_obj not in armatures:
                armatures.append(arm_obj)
                if include_armature_bones_in_object_mode:
                    bones_by_armature[arm_obj.name] = _select_armature_bones_smart(
                        arm_obj, max_bones=max_bones_per_armature, skip_minor_bones=skip_minor_bones
                    )

    seen: Set[str] = set()
    unique_arms: List[Any] = []
    for arm in armatures:
        if arm and arm.name not in seen:
            seen.add(arm.name)
            unique_arms.append(arm)

    return unique_arms, bones_by_armature


def extract_scene_context(
    context,
    frame_start: int,
    frame_end: int,
    include_armature_bones_in_object_mode: bool = True,
    include_existing_keyframes: bool = True,
    max_bones_per_armature: int = 80,
    skip_minor_bones: bool = True,
    body_mask: str = "AUTO",
) -> Dict[str, Any]:
    """Extract a lean, pure-skeletal JSON snapshot of selected Armatures & PoseBones."""
    scene = context.scene
    fps = scene.render.fps / (scene.render.fps_base or 1.0)
    frame_start = int(frame_start)
    frame_end = int(frame_end)
    if frame_end < frame_start:
        frame_start, frame_end = frame_end, frame_start

    target_arms, bones_by_armature = _collect_target_objects_and_bones(
        context,
        include_armature_bones_in_object_mode=include_armature_bones_in_object_mode,
        max_bones_per_armature=max_bones_per_armature,
        skip_minor_bones=skip_minor_bones,
    )

    armatures_data: List[Dict[str, Any]] = []
    total_bones = 0

    for arm in target_arms:
        pbones = bones_by_armature.get(arm.name, [])
        total_in_arm = len(arm.pose.bones) if arm.pose else 0
        active_mode = getattr(context, "mode", "OBJECT")
        selected_pose_count = len(getattr(context, "selected_pose_bones", []) or []) if active_mode == "POSE" else 0

        use_humanoid_mode = not (active_mode == "POSE" and 0 < selected_pose_count <= 5)
        hum_rig = detect_humanoid_rig(arm) if use_humanoid_mode else None

        arm_info: Dict[str, Any] = {
            "name": arm.name,
            "type": "ARMATURE",
            "total_bones_in_armature": total_in_arm,
            "body_mask": body_mask,
        }

        if hum_rig is not None:
            arm_info["humanoid_rig"] = hum_rig.to_context_dict()
            arm_info["bone_names_summary"] = [pb.name for pb in pbones]
            total_bones += len(pbones)
        else:
            extracted_bones = [_extract_pose_bone(arm, pb) for pb in pbones]
            total_bones += len(extracted_bones)
            orient_hint = _compute_rig_orientation_hint(arm)
            if orient_hint:
                arm_info["rig_orientation_hint"] = orient_hint
            arm_info["pose_bones"] = extracted_bones

        if total_in_arm > len(pbones):
            arm_info["omitted_bones_count"] = total_in_arm - len(pbones)

        if include_existing_keyframes:
            existing_kf = _extract_existing_bone_keyframes(
                arm,
                frame_start,
                frame_end,
                allowed_bone_names={pb.name for pb in pbones} if active_mode == "POSE" and selected_pose_count > 0 else None,
            )
            if existing_kf:
                arm_info["existing_mocap"] = existing_kf

        armatures_data.append(arm_info)

    return {
        "scene": {
            "name": scene.name,
            "fps": _round_float(fps, 3),
            "current_frame": int(scene.frame_current),
            "target_frame_range": [frame_start, frame_end],
            "duration_seconds": _round_float((frame_end - frame_start) / fps if fps > 0 else 0.0, 3),
            "active_mode": getattr(context, "mode", "OBJECT"),
            "edition": "skeletal_only_v3",
            "coordinate_system": "Blender right-handed Z-up: +X=Right, -Y=Front, +Y=Back, +Z=Up. Units: meters and degrees.",
        },
        "selection_summary": {
            "armature_count": len(armatures_data),
            "object_count": len(armatures_data),
            "bone_count": total_bones,
        },
        "targets": armatures_data,
    }


def format_context_human_summary(ctx: Dict[str, Any]) -> str:
    """Format a concise Chinese summary of the extracted skeletal context."""
    sc = ctx.get("scene", {})
    summ = ctx.get("selection_summary", {})
    lines = [
        f"场景: {sc.get('name', '?')} | FPS: {sc.get('fps', 24)} | 当前帧: {sc.get('current_frame', 1)}",
        f"目标帧范围: {sc.get('target_frame_range', [1, 48])} (时长 {sc.get('duration_seconds', 0)}s) | 模式: {sc.get('active_mode', 'OBJECT')}",
        f"已识别（纯骨骼专版）: {summ.get('armature_count', 0)} 套人物骨架, {summ.get('bone_count', 0)} 根核心骨骼",
        "-" * 50,
    ]
    for arm in ctx.get("targets", []):
        lines.append(
            f"[人物骨架] {arm['name']} (总计 {arm.get('total_bones_in_armature', 0)} 根骨骼, 遮罩={arm.get('body_mask', 'AUTO')})"
        )
        if arm.get("humanoid_rig"):
            hr = arm["humanoid_rig"]
            lines.append(
                f"  └ [人形解剖求解器已启用] 静息姿态={hr.get('rest_pose_type')}, "
                f"身高={hr.get('height_meters')}m, 手指支持(左:{hr.get('has_left_fingers')}, 右:{hr.get('has_right_fingers')})"
            )
        if arm.get("rig_orientation_hint"):
            lines.append(f"  └ 朝向提示: {arm['rig_orientation_hint']}")
        if arm.get("pose_bones"):
            lines.append(f"  └ 选中/核心骨骼 ({len(arm['pose_bones'])}):")
            for b in arm["pose_bones"]:
                role_tag = "根骨(可位移)" if b.get("is_root") else ("IK目标" if b.get("is_ik_target") else ("连接" if b.get("connected") else "FK子骨"))
                lines.append(f"     • {b['name']} (父:{b.get('parent') or '无'}, {role_tag}) 轴向[{b.get('axis_hint')}]")
        if arm.get("existing_mocap"):
            em = arm["existing_mocap"]
            lines.append(
                f"  └ 检测到区间已有动捕曲线: {em.get('animated_bone_count', 0)} 根骨骼有关键帧 ({em.get('range_in_window')})"
            )
    return "\n".join(lines)

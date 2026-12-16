"""Pure-Skeletal Motion Detail Repair & Non-Destructive AI Layer Refinement Engine (v3.0).

Solves the real-world gap between raw Text-to-Motion (HY-Motion) / Video Mocap (FlowHMR)
and final production polish:

1. Zero-cost Pure-Local Instant Repair Tools (0 API tokens, <0.1s, Undoable):
   - `repair_ground_feet`: Fixes slight foot floating or floor penetration inside a frame range
     while preserving true airborne jumps and smoothly fading at boundaries.
   - `repair_smooth_motion`: Gaussian quaternion-SLERP & root-location de-jitter inside a frame
     range on a selected body mask (e.g. shaky wrists/head/arms) with zero seam pop.
   - `repair_arm_clearance`: Local frame-range arm spread adjustment (`±deg`) to eliminate armor
     or torso clipping without re-baking the whole animation.

2. Non-Destructive Masked AI Layer Refinement (`apply_bone_layer_refinement`):
   - Preserves 100% of original mocap footwork, weight, and timing on unmasked bones.
   - Evaluates compact AI anatomical delta keyframes in LIVE character-facing space (follows
     the character's real-time yaw throughout turns/spins!), multiplies by a C2 quintic
     fade-in/fade-out envelope at `[frame_start, frame_end]`, and composes exact world-space
     rotational deltas onto existing pose curves in parent-to-child topological order.
   - Supports smooth finger hand-gesture blending (`fist`, `open`, `point`, `relaxed`,
     `snap_ready`, `snap_done`) over existing mocap hands.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .compat import get_fcurves_for_id, is_pose_bone_selected, tag_animation_areas_redraw
from .humanoid_rig import HAND_GESTURE_CURLS, HumanoidRigInfo, detect_humanoid_rig
from .motion_stitcher import _find_hips_bone_name, _measure_armature_rest_geometry, _quintic_smoothstep


BODY_MASK_ITEMS: List[Tuple[str, str, str]] = [
    ("AUTO", "自动按描述识别局部部位", "只修改 AI 实际调整的局部骨骼，其余全身动捕 100% 保留"),
    ("UPPER_BODY", "上半身 (脊柱+头+双臂+手)", "保留原有双腿脚步与重心，只修上半身动作"),
    ("ARMS_BOTH", "双臂与双手", "仅修改左右肩/上臂/前臂/手腕与手指"),
    ("LEFT_ARM", "仅左臂与左手", "只修左臂和左手，右臂/躯干/双腿完全不动"),
    ("RIGHT_ARM", "仅右臂与右手", "只修右臂和右手，左臂/躯干/双腿完全不动"),
    ("HEAD_NECK", "仅头颈与视线", "只修抬头/低头/转头看镜头/歪头，身体完全不动"),
    ("SPINE_TORSO", "仅脊柱与躯干", "只修弯腰/挺胸/扭腰/侧倾，四肢相对随动"),
    ("HANDS_FINGERS", "仅双手与手指手势", "只修手腕与握拳/张手/指点/打响指等手势"),
    ("LEGS_FEET", "仅双腿与双脚", "只修下肢迈步/屈膝/脚部细节"),
    ("SELECTED_BONES", "仅当前姿态模式选中骨骼", "精确限定只改你当前手动选中的骨骼"),
    ("ALL", "全身骨骼", "允许对全身骨骼生效（常用于全局平滑去抖）"),
]


@dataclass
class RepairReport:
    frames_modified: int = 0
    bones_modified: int = 0
    frame_start: int = 1
    frame_end: int = 1
    summary: str = ""
    warnings: List[str] = field(default_factory=list)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _boundary_fade_weight(frame: int, frame_start: int, frame_end: int, fade_frames: int) -> float:
    """C2 quintic fade-in/fade-out weight in [0, 1]; strictly 0 at boundaries when fade > 0."""
    span = frame_end - frame_start
    if span <= 0:
        return 1.0
    fade = max(0, min(int(fade_frames), span // 2))
    if fade <= 0:
        return 1.0
    if frame <= frame_start or frame >= frame_end:
        return 0.0
    d_in = frame - frame_start
    d_out = frame_end - frame
    w_in = _quintic_smoothstep(d_in / float(fade)) if d_in < fade else 1.0
    w_out = _quintic_smoothstep(d_out / float(fade)) if d_out < fade else 1.0
    return min(w_in, w_out)


def _get_pb_quat(pb):
    from mathutils import Quaternion

    if pb.rotation_mode == "QUATERNION":
        return pb.rotation_quaternion.copy().normalized()
    if pb.rotation_mode == "AXIS_ANGLE":
        aa = pb.rotation_axis_angle
        return Quaternion((aa[1], aa[2], aa[3]), aa[0]).normalized()
    return pb.rotation_euler.to_quaternion().normalized()


def _set_and_key_pb_quat(pb, q, frame: float, prev_q=None, euler_cache: Optional[Dict[str, Any]] = None):
    qn = q.copy().normalized()
    if prev_q is not None:
        qn.make_compatible(prev_q)
    if pb.rotation_mode == "QUATERNION":
        pb.rotation_quaternion = qn
        pb.keyframe_insert(data_path="rotation_quaternion", frame=frame)
    elif pb.rotation_mode == "AXIS_ANGLE":
        ax, ang = qn.to_axis_angle()
        pb.rotation_axis_angle = (ang, ax.x, ax.y, ax.z)
        pb.keyframe_insert(data_path="rotation_axis_angle", frame=frame)
    else:
        prev_e = euler_cache.get(pb.name) if euler_cache is not None else None
        e = qn.to_euler(pb.rotation_mode, prev_e) if prev_e is not None else qn.to_euler(pb.rotation_mode)
        pb.rotation_euler = e
        if euler_cache is not None:
            euler_cache[pb.name] = e.copy()
        pb.keyframe_insert(data_path="rotation_euler", frame=frame)
    return qn


def _collect_action_paths(action, paths: Set[str]) -> None:
    if action is None:
        return
    try:
        if hasattr(action, "layers"):
            for layer in action.layers:
                for strip in layer.strips:
                    for bag in getattr(strip, "channelbags", []):
                        for fc in bag.fcurves:
                            paths.add(fc.data_path)
    except Exception:
        pass
    try:
        legacy = getattr(action, "fcurves", None)
        if legacy is not None:
            for fc in legacy:
                paths.add(fc.data_path)
    except Exception:
        pass


def _animated_pose_paths(arm_obj) -> Set[str]:
    """Data paths whose pose values are driven by the active Action, drivers or NLA strips."""
    paths: Set[str] = set()
    ad = getattr(arm_obj, "animation_data", None)
    if not ad:
        return paths
    _collect_action_paths(getattr(ad, "action", None), paths)
    for fc in getattr(ad, "drivers", []):
        try:
            paths.add(fc.data_path)
        except Exception:
            pass
    for track in getattr(ad, "nla_tracks", []):
        if track.mute:
            continue
        for strip in track.strips:
            if getattr(strip, "mute", False):
                continue
            _collect_action_paths(getattr(strip, "action", None), paths)
    return paths


def _rot_q(axis, deg: float):
    from mathutils import Quaternion

    if abs(deg) < 1e-5 or axis.length < 1e-6:
        return Quaternion((1.0, 0.0, 0.0, 0.0))
    return Quaternion(axis.normalized(), math.radians(deg)).normalized()


def _bone_depth(pb) -> int:
    d = 0
    cur = pb.parent
    while cur is not None:
        d += 1
        cur = cur.parent
    return d


def _get_live_character_axes(arm_obj, rig: Optional[HumanoidRigInfo]):
    """Compute live horizontal facing axes (F, L, R, U) of the character at the current frame."""
    from mathutils import Vector

    arm_w = arm_obj.matrix_world
    up = Vector((0.0, 0.0, 1.0))

    if rig is not None:
        for l_slot, r_slot in (("left_arm", "right_arm"), ("left_upleg", "right_upleg")):
            if l_slot in rig.bones and r_slot in rig.bones:
                pb_l = arm_obj.pose.bones.get(rig.bones[l_slot])
                pb_r = arm_obj.pose.bones.get(rig.bones[r_slot])
                if pb_l and pb_r:
                    p_l = arm_w @ pb_l.head
                    p_r = arm_w @ pb_r.head
                    left_raw = p_l - p_r
                    left_raw.z = 0.0
                    if left_raw.length > 0.04:
                        left = left_raw.normalized()
                        right = -left
                        fwd = left.cross(up).normalized()
                        return fwd, left, right, up
        # Fallback: rotate rest forward by hips live orientation
        hips_pb = arm_obj.pose.bones.get(rig.bones["hips"])
        if hips_pb is not None:
            r_rest = (arm_w @ hips_pb.bone.matrix_local).to_3x3().to_quaternion().normalized()
            r_live = (arm_w @ hips_pb.matrix).to_3x3().to_quaternion().normalized()
            q_delta = (r_live @ r_rest.inverted()).normalized()
            fwd = q_delta @ rig.forward
            fwd.z = 0.0
            if fwd.length > 1e-4:
                fwd.normalize()
                left = up.cross(fwd).normalized()
                return fwd, left, -left, up
        return rig.forward.copy(), rig.left.copy(), rig.right.copy(), up

    # Generic non-humanoid fallback: Blender default -Y front, +X left
    fwd = Vector((0.0, -1.0, 0.0))
    left = Vector((1.0, 0.0, 0.0))
    return fwd, left, -left, up


def resolve_body_mask_bones(
    arm_obj,
    body_mask: str,
    rig: Optional[HumanoidRigInfo] = None,
    selected_pose_bones: Optional[Sequence[Any]] = None,
) -> Set[str]:
    """Resolve the set of allowed PoseBone names for a body mask."""
    if not arm_obj or arm_obj.type != "ARMATURE" or not arm_obj.pose:
        return set()

    mask = (body_mask or "AUTO").strip().upper()
    all_names = {pb.name for pb in arm_obj.pose.bones}

    if mask in {"ALL", "AUTO"}:
        return all_names

    if mask == "SELECTED_BONES":
        if selected_pose_bones:
            return {pb.name for pb in selected_pose_bones if pb.name in all_names}
        sel = {pb.name for pb in arm_obj.pose.bones if is_pose_bone_selected(pb)}
        return sel or all_names

    if rig is None:
        rig = detect_humanoid_rig(arm_obj)
    if rig is None:
        # Non-humanoid fallback by keyword matching
        kw_map = {
            "HEAD_NECK": ("head", "neck", "jaw", "eye"),
            "SPINE_TORSO": ("spine", "chest", "torso", "rib", "waist"),
            "LEFT_ARM": ("leftarm", "arm.l", "arm_l", "shoulder.l", "shoulder_l", "hand.l", "hand_l", "forearm.l"),
            "RIGHT_ARM": ("rightarm", "arm.r", "arm_r", "shoulder.r", "shoulder_r", "hand.r", "hand_r", "forearm.r"),
            "ARMS_BOTH": ("arm", "shoulder", "clavicle", "elbow", "wrist", "hand", "finger", "thumb", "index"),
            "HANDS_FINGERS": ("hand", "wrist", "thumb", "index", "middle", "ring", "pinky", "finger"),
            "LEGS_FEET": ("leg", "thigh", "calf", "shin", "knee", "foot", "ankle", "toe"),
            "UPPER_BODY": ("spine", "chest", "neck", "head", "arm", "shoulder", "hand", "finger", "thumb"),
        }
        kws = kw_map.get(mask)
        if not kws:
            return all_names
        matched = {n for n in all_names if any(k in n.lower() for k in kws)}
        return matched or all_names

    def _fingers_for(side: str) -> Set[str]:
        out: Set[str] = set()
        for blist in rig.fingers.get(side, {}).values():
            out.update(blist)
        return out

    slot_groups: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
        "HEAD_NECK": (("neck", "head"), ()),
        "SPINE_TORSO": (("spine", "spine1", "spine2"), ()),
        "LEFT_ARM": (("left_shoulder", "left_arm", "left_forearm", "left_hand"), ("left",)),
        "RIGHT_ARM": (("right_shoulder", "right_arm", "right_forearm", "right_hand"), ("right",)),
        "ARMS_BOTH": (
            (
                "left_shoulder", "left_arm", "left_forearm", "left_hand",
                "right_shoulder", "right_arm", "right_forearm", "right_hand",
            ),
            ("left", "right"),
        ),
        "HANDS_FINGERS": (("left_hand", "right_hand"), ("left", "right")),
        "UPPER_BODY": (
            (
                "spine", "spine1", "spine2", "neck", "head",
                "left_shoulder", "left_arm", "left_forearm", "left_hand",
                "right_shoulder", "right_arm", "right_forearm", "right_hand",
            ),
            ("left", "right"),
        ),
        "LEGS_FEET": (
            (
                "left_upleg", "left_leg", "left_foot", "left_toe",
                "right_upleg", "right_leg", "right_foot", "right_toe",
            ),
            (),
        ),
    }

    slots, finger_sides = slot_groups.get(mask, (tuple(rig.bones.keys()), ("left", "right")))
    result: Set[str] = set()
    for s in slots:
        bn = rig.bones.get(s)
        if bn and bn in all_names:
            result.add(bn)
    for side in finger_sides:
        result.update(_fingers_for(side) & all_names)
    return result


def _compose_world_delta_onto_pb(arm_obj, pb, q_delta_w):
    """Return new local pose quaternion that rotates `pb`'s current world orientation by `q_delta_w`."""
    q_local_curr = _get_pb_quat(pb)
    r_curr_w = (arm_obj.matrix_world @ pb.matrix).to_3x3().to_quaternion().normalized()
    return (q_local_curr @ r_curr_w.inverted() @ q_delta_w @ r_curr_w).normalized()


def _average_quaternions_weighted(quats: List[Any], weights: List[float]):
    """Compute hemisphere-aligned weighted average quaternion."""
    from mathutils import Quaternion

    if not quats:
        return Quaternion((1.0, 0.0, 0.0, 0.0))
    ref = quats[0]
    w_sum = 0.0
    x_sum = 0.0
    y_sum = 0.0
    z_sum = 0.0
    for q, wt in zip(quats, weights):
        if wt <= 0.0:
            continue
        sgn = -1.0 if ref.dot(q) < 0.0 else 1.0
        w_sum += wt * sgn * q.w
        x_sum += wt * sgn * q.x
        y_sum += wt * sgn * q.y
        z_sum += wt * sgn * q.z
    out = Quaternion((w_sum, x_sum, y_sum, z_sum))
    if out.magnitude < 1e-8:
        return ref.copy().normalized()
    out.normalize()
    return out


# ==============================================================================
# 1. Zero-Cost Pure-Local Instant Repair Tools
# ==============================================================================


def repair_ground_feet(
    context,
    arm_obj,
    frame_start: int,
    frame_end: int,
    fade_frames: int = 6,
    max_airborne_gap_m: float = 0.14,
) -> RepairReport:
    """Fix slight foot floating or floor penetration in `[frame_start, frame_end]` with C2 boundary fade.

    - Any foot dipping below `floor_z` is ALWAYS lifted back onto the floor.
    - Any foot floating slightly above floor (`<= max_airborne_gap_m`) is gently grounded.
    - True high jumps (`min_z - floor_z > max_airborne_gap_m`) are preserved untouched!
    """
    from mathutils import Vector

    f_start = int(min(frame_start, frame_end))
    f_end = int(max(frame_start, frame_end))
    report = RepairReport(frame_start=f_start, frame_end=f_end)

    if not arm_obj or arm_obj.type != "ARMATURE" or not arm_obj.pose:
        raise RuntimeError("请先选中一个有效的人物骨架（Armature）。")

    hips_name = _find_hips_bone_name(arm_obj)
    if not hips_name:
        raise RuntimeError(f"骨架 `{arm_obj.name}` 未找到根骨骼（Hips）。")

    rig = detect_humanoid_rig(arm_obj)
    _, rest_floor_z, _ = _measure_armature_rest_geometry(arm_obj, hips_name)
    floor_z = rig.rest_floor_z if rig is not None else rest_floor_z

    if rig is not None:
        foot_bones = [rig.bones[s] for s in ("left_foot", "right_foot", "left_toe", "right_toe") if s in rig.bones]
    else:
        foot_bones = [
            pb.name for pb in arm_obj.pose.bones
            if any(k in pb.name.lower() for k in ("foot", "toe", "ankle")) and "end" not in pb.name.lower()
        ]
    if not foot_bones:
        raise RuntimeError(f"骨架 `{arm_obj.name}` 未识别到脚部骨骼，无法执行脚底贴地修复。")

    scene = context.scene
    orig_frame = scene.frame_current
    arm_w = arm_obj.matrix_world
    hips_pb = arm_obj.pose.bones[hips_name]
    hips_space_3x3 = (arm_w @ hips_pb.bone.matrix_local).to_3x3()
    hips_space_inv = hips_space_3x3.inverted()

    # Pass 1: Sample original hips local location & raw required world dz per frame
    frames = list(range(f_start, f_end + 1))
    orig_locs: List[Vector] = []
    raw_dz: List[float] = []
    for f in frames:
        scene.frame_set(f)
        context.view_layer.update()
        orig_locs.append(hips_pb.location.copy())
        min_z = min(
            min((arm_w @ arm_obj.pose.bones[bn].head).z, (arm_w @ arm_obj.pose.bones[bn].tail).z)
            for bn in foot_bones
        )
        gap = min_z - floor_z
        if gap < -0.0015:
            # Sunk below floor -> always lift cleanly
            raw_dz.append(floor_z - min_z)
        elif 0.0015 < gap <= float(max_airborne_gap_m):
            # Mild unintentional floating -> smoothly pull to floor (taper near threshold so jump takeoff is smooth)
            taper = 1.0 - _quintic_smoothstep(max(0.0, (gap - max_airborne_gap_m * 0.65) / max(1e-4, max_airborne_gap_m * 0.35)))
            raw_dz.append((floor_z - min_z) * taper)
        else:
            raw_dz.append(0.0)

    # Pass 2: Light 3-frame smoothing on dz so jump/landing transitions never pop
    n = len(frames)
    smooth_dz: List[float] = []
    for i in range(n):
        acc = 0.0
        w_tot = 0.0
        for d, wt in ((-1, 0.25), (0, 0.50), (1, 0.25)):
            j = max(0, min(n - 1, i + d))
            acc += raw_dz[j] * wt
            w_tot += wt
        smooth_dz.append(acc / w_tot)

    # Pass 3: Apply with boundary fade envelope
    modified = 0
    for i, f in enumerate(frames):
        w = _boundary_fade_weight(f, f_start, f_end, fade_frames)
        dz = smooth_dz[i] * w
        if abs(dz) > 1e-4:
            modified += 1
        delta_local = hips_space_inv @ Vector((0.0, 0.0, dz))
        hips_pb.location = orig_locs[i] + delta_local
        hips_pb.keyframe_insert(data_path="location", frame=float(f))

    for fc in get_fcurves_for_id(arm_obj):
        try:
            fc.update()
        except Exception:
            pass

    scene.frame_set(orig_frame)
    context.view_layer.update()
    tag_animation_areas_redraw(context)

    report.frames_modified = modified
    report.bones_modified = 1 if modified > 0 else 0
    report.summary = f"脚底贴地校正完成：帧 {f_start}~{f_end} 共修正 {modified} 帧（基准地面 Z={floor_z:.3f}m）。"
    return report


def repair_smooth_motion(
    context,
    arm_obj,
    frame_start: int,
    frame_end: int,
    body_mask: str = "ARMS_BOTH",
    strength: float = 0.65,
    window_radius: int = 2,
    fade_frames: int = 6,
    selected_pose_bones: Optional[Sequence[Any]] = None,
) -> RepairReport:
    """Gaussian quaternion-SLERP smoothing inside `[frame_start, frame_end]` on masked bones only."""
    from mathutils import Vector

    f_start = int(min(frame_start, frame_end))
    f_end = int(max(frame_start, frame_end))
    strength = _clamp(strength, 0.05, 1.0)
    radius = max(1, min(6, int(window_radius)))
    report = RepairReport(frame_start=f_start, frame_end=f_end)

    if not arm_obj or arm_obj.type != "ARMATURE" or not arm_obj.pose:
        raise RuntimeError("请先选中一个有效的人物骨架（Armature）。")

    rig = detect_humanoid_rig(arm_obj)
    target_bones = sorted(resolve_body_mask_bones(arm_obj, body_mask, rig=rig, selected_pose_bones=selected_pose_bones))
    if not target_bones:
        raise RuntimeError("当前部位遮罩未匹配到任何骨骼。")

    hips_name = _find_hips_bone_name(arm_obj)
    smooth_hips_loc = hips_name in target_bones and body_mask in {"ALL", "SELECTED_BONES", "AUTO"}

    scene = context.scene
    orig_frame = scene.frame_current

    # Sample padded window [f_start - radius, f_end + radius]
    pad_start = f_start - radius
    pad_end = f_end + radius
    sample_frames = list(range(pad_start, pad_end + 1))

    rot_samples: Dict[str, List[Any]] = {bn: [] for bn in target_bones}
    loc_samples: List[Vector] = []

    for f in sample_frames:
        scene.frame_set(f)
        context.view_layer.update()
        for bn in target_bones:
            rot_samples[bn].append(_get_pb_quat(arm_obj.pose.bones[bn]))
        if smooth_hips_loc and hips_name:
            loc_samples.append(arm_obj.pose.bones[hips_name].location.copy())

    # Gaussian kernel weights
    sigma = max(0.8, radius * 0.6)
    kernel = [math.exp(-0.5 * ((d / sigma) ** 2)) for d in range(-radius, radius + 1)]
    k_sum = sum(kernel)
    kernel = [w / k_sum for w in kernel]

    prev_q: Dict[str, Any] = {}
    prev_e: Dict[str, Any] = {}
    num_out = f_end - f_start + 1
    for idx in range(num_out):
        f = f_start + idx
        sample_i = idx + radius
        w_env = _boundary_fade_weight(f, f_start, f_end, fade_frames) * strength

        for bn in target_bones:
            pb = arm_obj.pose.bones[bn]
            q_orig = rot_samples[bn][sample_i]
            if w_env > 1e-4:
                window_qs = rot_samples[bn][sample_i - radius : sample_i + radius + 1]
                q_avg = _average_quaternions_weighted(window_qs, kernel)
                q_blend = q_orig.slerp(q_avg, w_env).normalized()
            else:
                q_blend = q_orig
            prev_q[bn] = _set_and_key_pb_quat(pb, q_blend, float(f), prev_q.get(bn), prev_e)

        if smooth_hips_loc and hips_name:
            hips_pb = arm_obj.pose.bones[hips_name]
            l_orig = loc_samples[sample_i]
            if w_env > 1e-4:
                l_avg = Vector((0.0, 0.0, 0.0))
                for k_i, wt in enumerate(kernel):
                    l_avg += loc_samples[sample_i - radius + k_i] * wt
                l_blend = l_orig.lerp(l_avg, w_env)
            else:
                l_blend = l_orig
            hips_pb.location = l_blend
            hips_pb.keyframe_insert(data_path="location", frame=float(f))

    for fc in get_fcurves_for_id(arm_obj):
        try:
            fc.update()
        except Exception:
            pass

    scene.frame_set(orig_frame)
    context.view_layer.update()
    tag_animation_areas_redraw(context)

    report.frames_modified = num_out
    report.bones_modified = len(target_bones)
    report.summary = f"平滑去抖完成：{len(target_bones)} 根骨骼 × {num_out} 帧（强度 {int(strength * 100)}%）。"
    return report


def repair_arm_clearance(
    context,
    arm_obj,
    frame_start: int,
    frame_end: int,
    delta_spread_deg: float = 12.0,
    side: str = "BOTH",
    fade_frames: int = 8,
) -> RepairReport:
    """Non-destructively spread left/right/both upper arms outward in `[frame_start, frame_end]`."""
    f_start = int(min(frame_start, frame_end))
    f_end = int(max(frame_start, frame_end))
    report = RepairReport(frame_start=f_start, frame_end=f_end)

    if not arm_obj or arm_obj.type != "ARMATURE" or not arm_obj.pose:
        raise RuntimeError("请先选中一个有效的人物骨架（Armature）。")

    rig = detect_humanoid_rig(arm_obj)
    if rig is None:
        raise RuntimeError(f"骨架 `{arm_obj.name}` 未识别为标准人形骨架，无法自动定位手臂。")

    sides = []
    if side in {"BOTH", "LEFT"} and "left_arm" in rig.bones:
        sides.append(("left", rig.bones["left_arm"]))
    if side in {"BOTH", "RIGHT"} and "right_arm" in rig.bones:
        sides.append(("right", rig.bones["right_arm"]))
    if not sides:
        raise RuntimeError("未找到可调整的手臂骨骼。")

    scene = context.scene
    orig_frame = scene.frame_current
    frames = list(range(f_start, f_end + 1))

    # Sample original arm quaternions + live forward axis per frame
    sampled_rows: List[Tuple[int, Dict[str, Any]]] = []
    for f in frames:
        scene.frame_set(f)
        context.view_layer.update()
        w = _boundary_fade_weight(f, f_start, f_end, fade_frames)
        fwd, _left, _right, _up = _get_live_character_axes(arm_obj, rig)
        new_qs: Dict[str, Any] = {}
        for s_name, bname in sides:
            pb = arm_obj.pose.bones[bname]
            if w > 1e-4 and abs(delta_spread_deg) > 1e-4:
                axis = fwd if s_name == "left" else -fwd
                q_delta_w = _rot_q(axis, delta_spread_deg * w)
                new_qs[bname] = _compose_world_delta_onto_pb(arm_obj, pb, q_delta_w)
            else:
                new_qs[bname] = _get_pb_quat(pb)
        sampled_rows.append((f, new_qs))

    prev_q: Dict[str, Any] = {}
    prev_e: Dict[str, Any] = {}
    for f, new_qs in sampled_rows:
        for bname, q_new in new_qs.items():
            pb = arm_obj.pose.bones[bname]
            prev_q[bname] = _set_and_key_pb_quat(pb, q_new, float(f), prev_q.get(bname), prev_e)

    for fc in get_fcurves_for_id(arm_obj):
        try:
            fc.update()
        except Exception:
            pass

    scene.frame_set(orig_frame)
    context.view_layer.update()
    tag_animation_areas_redraw(context)

    report.frames_modified = len(frames)
    report.bones_modified = len(sides)
    report.summary = (
        f"局部手臂防穿模完成：帧 {f_start}~{f_end} 外展 {delta_spread_deg:+.1f}°（过渡 {fade_frames} 帧）。"
    )
    return report


# ==============================================================================
# 2. Non-Destructive Masked AI Layer Refinement (`bone_layer_refine`)
# ==============================================================================


def _interp_scalar_kfs(kfs: List[Dict[str, Any]], key: str, frame: float, subkey: Optional[str] = None) -> float:
    """C2 quintic smoothstep interpolation of a scalar delta field across sparse AI control keyframes."""
    pts: List[Tuple[float, float]] = []
    for kf in kfs:
        if subkey is not None:
            sub = kf.get(key)
            if isinstance(sub, dict) and subkey in sub and sub[subkey] is not None:
                pts.append((float(kf["frame"]), float(sub[subkey])))
        else:
            if key in kf and kf[key] is not None:
                pts.append((float(kf["frame"]), float(kf[key])))
    if not pts:
        return 0.0
    if frame <= pts[0][0]:
        return pts[0][1]
    if frame >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        f0, v0 = pts[i]
        f1, v1 = pts[i + 1]
        if f0 <= frame <= f1:
            if f1 - f0 < 1e-5:
                return v1
            u = _quintic_smoothstep((frame - f0) / (f1 - f0))
            return v0 + (v1 - v0) * u
    return pts[-1][1]


def _interp_vec3_kfs(kfs: List[Dict[str, Any]], key: str, frame: float, subkey: Optional[str] = None) -> Tuple[float, float, float]:
    pts: List[Tuple[float, Tuple[float, float, float]]] = []
    for kf in kfs:
        val = kf.get(key)
        if subkey is not None:
            if isinstance(val, dict) and subkey in val and val[subkey] is not None:
                v = val[subkey]
                if len(v) == 3:
                    pts.append((float(kf["frame"]), (float(v[0]), float(v[1]), float(v[2]))))
        elif isinstance(val, (list, tuple)) and len(val) == 3:
            pts.append((float(kf["frame"]), (float(val[0]), float(val[1]), float(val[2]))))
    if not pts:
        return (0.0, 0.0, 0.0)
    if frame <= pts[0][0]:
        return pts[0][1]
    if frame >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        f0, v0 = pts[i]
        f1, v1 = pts[i + 1]
        if f0 <= frame <= f1:
            if f1 - f0 < 1e-5:
                return v1
            u = _quintic_smoothstep((frame - f0) / (f1 - f0))
            return (
                v0[0] + (v1[0] - v0[0]) * u,
                v0[1] + (v1[1] - v0[1]) * u,
                v0[2] + (v1[2] - v0[2]) * u,
            )
    return pts[-1][1]


def _resolve_active_hand_pose(kfs: List[Dict[str, Any]], key: str, frame: float) -> Optional[str]:
    pts: List[Tuple[float, str]] = []
    for kf in kfs:
        val = kf.get(key)
        if isinstance(val, str) and val.strip().lower() in HAND_GESTURE_CURLS:
            pts.append((float(kf["frame"]), val.strip().lower()))
    if not pts:
        return None
    active = pts[0][1]
    for kf_f, pose_name in pts:
        if kf_f <= frame + 1e-4:
            active = pose_name
    return active


def _compute_finger_target_local_quats(
    arm_obj,
    rig: HumanoidRigInfo,
    side: str,
    pose_name: str,
) -> Dict[str, Any]:
    """Compute exact local pose quaternions for every finger bone of `side` for `pose_name`."""
    out: Dict[str, Any] = {}
    curls = HAND_GESTURE_CURLS.get(pose_name)
    if not curls:
        return out
    arm_w = arm_obj.matrix_world
    palm_in = rig.palm_in_rest_l if side == "left" else rig.palm_in_rest_r
    wrist_axis = rig.wrist_flex_axis_rest_l if side == "left" else rig.wrist_flex_axis_rest_r
    for fg, bone_list in rig.fingers.get(side, {}).items():
        if not bone_list:
            continue
        prox_snap = rig.bone_snapshots.get(bone_list[0])
        if prox_snap is None:
            continue
        curl_ax = prox_snap["rest_dir_world"].cross(palm_in)
        if curl_ax.length < 0.15:
            curl_ax = wrist_axis
        else:
            curl_ax = curl_ax.normalized()
        seg_angles = curls.get(fg, (8.0, 10.0, 6.0))
        for seg_i, fb_name in enumerate(bone_list):
            pb = arm_obj.pose.bones.get(fb_name)
            if pb is None:
                continue
            ang = seg_angles[min(seg_i, len(seg_angles) - 1)]
            q_w = _rot_q(curl_ax, ang)
            r_rest_w = (arm_w @ pb.bone.matrix_local).to_3x3().to_quaternion().normalized()
            out[fb_name] = (r_rest_w.inverted() @ q_w @ r_rest_w).normalized()
    return out


def apply_bone_layer_refinement(
    context,
    arm_obj,
    track: Dict[str, Any],
    frame_start: int,
    frame_end: int,
    body_mask: str = "AUTO",
    fade_frames: int = 8,
    enable_hand_gestures: bool = True,
    selected_pose_bones: Optional[Sequence[Any]] = None,
) -> RepairReport:
    """Apply a non-destructive `bone_layer_refine` track on top of existing mocap curves!

    - Only modifies bones inside `body_mask` that actually have non-zero deltas.
    - Leaves all other bones (e.g. legs/hips during upper-body fixes) 100% untouched!
    - Smoothly fades in/out over `fade_frames` so start/end frames match original mocap with zero pop!
    """
    from mathutils import Euler, Vector

    f_start = int(min(frame_start, frame_end))
    f_end = int(max(frame_start, frame_end))
    report = RepairReport(frame_start=f_start, frame_end=f_end)

    if not arm_obj or arm_obj.type != "ARMATURE" or not arm_obj.pose:
        raise RuntimeError("请先选中一个有效的人物骨架（Armature）。")

    kfs = sorted(track.get("keyframes") or [], key=lambda k: float(k.get("frame", f_start)))
    if not kfs:
        report.warnings.append("局部精修轨道没有关键帧，已跳过。")
        return report

    # Respect track-level fade_frames if provided, else UI fade_frames
    eff_fade = int(track.get("fade_frames", fade_frames))
    eff_mask = str(track.get("body_mask") or body_mask or "AUTO").strip().upper()
    if body_mask and body_mask.strip().upper() != "AUTO":
        # User's explicit UI body mask ALWAYS wins as safety guard!
        eff_mask = body_mask.strip().upper()

    rig = detect_humanoid_rig(arm_obj)
    allowed_bones = resolve_body_mask_bones(arm_obj, eff_mask, rig=rig, selected_pose_bones=selected_pose_bones)
    if not allowed_bones:
        report.warnings.append(f"部位遮罩 `{eff_mask}` 未匹配到可修改骨骼。")
        return report

    # Determine which specific bones are actually touched by this refine track
    active_bones: Set[str] = set()
    active_hips_loc = False

    has_hips_rot = any(any(k in kf for k in ("hips_yaw_delta", "hips_pitch_delta", "hips_roll_delta")) for kf in kfs)
    has_hips_pos = any(any(k in kf for k in ("hips_dz_m", "hips_offset")) for kf in kfs)
    has_spine = any(any(k in kf for k in ("spine_lean_delta", "spine_twist_delta", "spine_tilt_delta")) for kf in kfs)
    has_head = any(any(k in kf for k in ("head_nod_delta", "head_turn_delta", "head_tilt_delta")) for kf in kfs)
    has_side_arm = {
        s: any(isinstance(kf.get(f"{s}_arm"), dict) and bool(kf[f"{s}_arm"]) for kf in kfs)
        for s in ("left", "right")
    }
    has_side_hand = {
        s: enable_hand_gestures and any(kf.get(f"{s}_hand_pose") in HAND_GESTURE_CURLS for kf in kfs)
        for s in ("left", "right")
    }
    has_side_leg = {
        s: any(isinstance(kf.get(f"{s}_leg"), dict) and bool(kf[f"{s}_leg"]) for kf in kfs)
        for s in ("left", "right")
    }
    custom_bone_names: Set[str] = set()
    for kf in kfs:
        bd = kf.get("bone_deltas")
        if isinstance(bd, dict):
            for bname in bd.keys():
                if bname in arm_obj.pose.bones and bname in allowed_bones:
                    custom_bone_names.add(bname)

    if rig is not None:
        if has_hips_rot and rig.bones["hips"] in allowed_bones:
            active_bones.add(rig.bones["hips"])
        if has_hips_pos and (eff_mask in {"AUTO", "ALL", "LEGS_FEET", "SELECTED_BONES"} or rig.bones["hips"] in allowed_bones):
            active_hips_loc = True
        if has_spine:
            for s in ("spine", "spine1", "spine2"):
                if s in rig.bones and rig.bones[s] in allowed_bones:
                    active_bones.add(rig.bones[s])
        if has_head:
            for s in ("neck", "head"):
                if s in rig.bones and rig.bones[s] in allowed_bones:
                    active_bones.add(rig.bones[s])
        for s in ("left", "right"):
            if has_side_arm[s]:
                for slot in (f"{s}_shoulder", f"{s}_arm", f"{s}_forearm", f"{s}_hand"):
                    if slot in rig.bones and rig.bones[slot] in allowed_bones:
                        active_bones.add(rig.bones[slot])
            if has_side_hand[s]:
                for blist in rig.fingers.get(s, {}).values():
                    for fb in blist:
                        if fb in allowed_bones:
                            active_bones.add(fb)
            if has_side_leg[s]:
                for slot in (f"{s}_upleg", f"{s}_leg", f"{s}_foot"):
                    if slot in rig.bones and rig.bones[slot] in allowed_bones:
                        active_bones.add(rig.bones[slot])
    active_bones.update(custom_bone_names)

    if not active_bones and not active_hips_loc:
        report.warnings.append("AI 返回的精修指令在当前部位遮罩内没有产生有效骨骼变化。")
        return report

    # Sort active bones strictly parent-before-child so hierarchical FK updates stay exact!
    ordered_bones = sorted(active_bones, key=lambda bn: (_bone_depth(arm_obj.pose.bones[bn]), bn))

    # Precompute rest world rotations for live anatomical hinge transforms (elbow/wrist/knee)
    arm_w = arm_obj.matrix_world
    rest_q_w: Dict[str, Any] = {
        bn: (arm_w @ arm_obj.pose.bones[bn].bone.matrix_local).to_3x3().to_quaternion().normalized()
        for bn in ordered_bones
    }
    finger_pose_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}

    hips_name = rig.bones["hips"] if rig is not None else _find_hips_bone_name(arm_obj)
    hips_pb = arm_obj.pose.bones.get(hips_name) if hips_name else None
    hips_space_inv = (arm_w @ hips_pb.bone.matrix_local).to_3x3().inverted() if hips_pb is not None else None

    scene = context.scene
    orig_frame = scene.frame_current
    frames = list(range(f_start, f_end + 1))

    # Pass 1: Sample & compute modified poses frame-by-frame WITHOUT mutating F-Curves yet!
    # Wait: because modifying a parent bone at frame `f` shifts `pb.matrix` for its child bones,
    # we temporarily set pose bone rotation at frame `f`, call `view_layer.update()`, record
    # the computed local quaternion for every modified bone, and only insert keyframes in Pass 2!
    baked_rot_rows: List[Tuple[int, Dict[str, Any]]] = []
    baked_loc_rows: List[Tuple[int, Any]] = []

    spine_slots = [s for s in ("spine", "spine1", "spine2") if rig is not None and s in rig.bones and rig.bones[s] in active_bones]
    spine_weights = {1: (1.0,), 2: (0.45, 0.55), 3: (0.28, 0.36, 0.36)}.get(len(spine_slots), ())
    spine_weight_by_bone = {rig.bones[s]: wt for s, wt in zip(spine_slots, spine_weights)} if rig else {}

    neck_in = bool(rig and "neck" in rig.bones and rig.bones["neck"] in active_bones)
    head_in = bool(rig and "head" in rig.bones and rig.bones["head"] in active_bones)

    # Unkeyed pose channels are not reset by frame_set(); snapshot the base pose so each frame
    # starts clean instead of accumulating the temporary in-memory edits made for parent evaluation.
    base_channels: Dict[str, Any] = {}
    for bn in ordered_bones:
        pb = arm_obj.pose.bones[bn]
        base_channels[bn] = (tuple(pb.rotation_quaternion), tuple(pb.rotation_euler), tuple(pb.rotation_axis_angle))
    base_hips_loc = hips_pb.location.copy() if hips_pb is not None else None
    animated_paths = _animated_pose_paths(arm_obj)

    def _reset_unkeyed_channels() -> None:
        for bn in ordered_bones:
            pb = arm_obj.pose.bones[bn]
            path = pb.path_from_id()
            if (path + ".rotation_quaternion" in animated_paths or path + ".rotation_euler" in animated_paths
                    or path + ".rotation_axis_angle" in animated_paths):
                continue
            q0, e0, a0 = base_channels[bn]
            if tuple(pb.rotation_quaternion) != q0:
                pb.rotation_quaternion = q0
            if tuple(pb.rotation_euler) != e0:
                pb.rotation_euler = e0
            if tuple(pb.rotation_axis_angle) != a0:
                pb.rotation_axis_angle = a0
        if hips_pb is not None and base_hips_loc is not None:
            if hips_pb.path_from_id() + ".location" not in animated_paths and tuple(hips_pb.location) != tuple(base_hips_loc):
                hips_pb.location = base_hips_loc

    for f in frames:
        scene.frame_set(f)
        _reset_unkeyed_channels()
        context.view_layer.update()
        w = _boundary_fade_weight(f, f_start, f_end, eff_fade)
        fwd, left, right, up = _get_live_character_axes(arm_obj, rig)

        # Hips vertical/world offset
        if active_hips_loc and hips_pb is not None and hips_space_inv is not None:
            orig_loc = hips_pb.location.copy()
            if w > 1e-4:
                dz_m = _interp_scalar_kfs(kfs, "hips_dz_m", float(f))
                off_xyz = _interp_vec3_kfs(kfs, "hips_offset", float(f))
                world_delta = Vector((off_xyz[0] * w, off_xyz[1] * w, (off_xyz[2] + dz_m) * w))
                baked_loc_rows.append((f, orig_loc + (hips_space_inv @ world_delta)))
            else:
                baked_loc_rows.append((f, orig_loc))

        # Pre-evaluate scalar deltas for this frame
        hips_yaw_d = _clamp(_interp_scalar_kfs(kfs, "hips_yaw_delta", float(f)), -180.0, 180.0) * w
        hips_pitch_d = _clamp(_interp_scalar_kfs(kfs, "hips_pitch_delta", float(f)), -90.0, 90.0) * w
        hips_roll_d = _clamp(_interp_scalar_kfs(kfs, "hips_roll_delta", float(f)), -90.0, 90.0) * w

        sp_lean_d = _clamp(_interp_scalar_kfs(kfs, "spine_lean_delta", float(f)), -60.0, 75.0) * w
        sp_twist_d = _clamp(_interp_scalar_kfs(kfs, "spine_twist_delta", float(f)), -75.0, 75.0) * w
        sp_tilt_d = _clamp(_interp_scalar_kfs(kfs, "spine_tilt_delta", float(f)), -50.0, 50.0) * w

        hd_nod_d = _clamp(_interp_scalar_kfs(kfs, "head_nod_delta", float(f)), -50.0, 55.0) * w
        hd_turn_d = _clamp(_interp_scalar_kfs(kfs, "head_turn_delta", float(f)), -75.0, 75.0) * w
        hd_tilt_d = _clamp(_interp_scalar_kfs(kfs, "head_tilt_delta", float(f)), -40.0, 40.0) * w

        # Active finger targets for this frame
        finger_targets: Dict[str, Any] = {}
        if rig is not None and enable_hand_gestures and w > 1e-4:
            for side in ("left", "right"):
                if not has_side_hand[side]:
                    continue
                pose_name = _resolve_active_hand_pose(kfs, f"{side}_hand_pose", float(f))
                if pose_name:
                    ckey = (side, pose_name)
                    if ckey not in finger_pose_cache:
                        finger_pose_cache[ckey] = _compute_finger_target_local_quats(arm_obj, rig, side, pose_name)
                    finger_targets.update(finger_pose_cache[ckey])

        row_quats: Dict[str, Any] = {}

        # Process strictly parent -> child so child `pb.matrix` reflects parent refinement!
        for bn in ordered_bones:
            pb = arm_obj.pose.bones[bn]
            q_orig = _get_pb_quat(pb)
            if w <= 1e-4:
                row_quats[bn] = q_orig
                continue

            # 1. Finger gesture smooth SLERP blend
            if bn in finger_targets:
                q_new = q_orig.slerp(finger_targets[bn], w).normalized()
                row_quats[bn] = q_new
                continue

            # 2. Compute world-space additive delta rotation `q_delta_w`
            q_delta_w = None

            if rig is not None:
                if bn == rig.bones.get("hips") and has_hips_rot:
                    q_delta_w = (_rot_q(up, hips_yaw_d) @ _rot_q(left, hips_pitch_d) @ _rot_q(fwd, hips_roll_d)).normalized()
                elif bn in spine_weight_by_bone:
                    sw = spine_weight_by_bone[bn]
                    q_delta_w = (
                        _rot_q(up, sp_twist_d * sw) @ _rot_q(left, sp_lean_d * sw) @ _rot_q(fwd, sp_tilt_d * sw)
                    ).normalized()
                elif bn == rig.bones.get("neck") and has_head:
                    nw = 0.35 if head_in else 1.0
                    q_delta_w = (
                        _rot_q(up, hd_turn_d * nw) @ _rot_q(left, hd_nod_d * nw) @ _rot_q(fwd, hd_tilt_d * nw)
                    ).normalized()
                elif bn == rig.bones.get("head") and has_head:
                    hw = 0.65 if neck_in else 1.0
                    q_delta_w = (
                        _rot_q(up, hd_turn_d * hw) @ _rot_q(left, hd_nod_d * hw) @ _rot_q(fwd, hd_tilt_d * hw)
                    ).normalized()
                else:
                    # Check arms & legs
                    for side in ("left", "right"):
                        side_axis = fwd if side == "left" else -fwd
                        if bn == rig.bones.get(f"{side}_shoulder") and has_side_arm[side]:
                            sh_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_arm", float(f), "shoulder_lift_delta"), -25.0, 35.0) * w
                            if abs(sh_d) > 1e-4:
                                sh_ax = -fwd if side == "left" else fwd
                                q_delta_w = _rot_q(sh_ax, sh_d)
                            break
                        if bn == rig.bones.get(f"{side}_arm") and has_side_arm[side]:
                            rf_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_arm", float(f), "raise_front_delta"), -120.0, 140.0) * w
                            rs_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_arm", float(f), "raise_side_delta"), -90.0, 120.0) * w
                            tw_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_arm", float(f), "twist_delta"), -90.0, 90.0) * w
                            if abs(rf_d) > 1e-4 or abs(rs_d) > 1e-4 or abs(tw_d) > 1e-4:
                                d_arm_live = (arm_w @ pb.tail) - (arm_w @ pb.head)
                                tw_ax = (-d_arm_live.normalized() if side == "left" else d_arm_live.normalized()) if d_arm_live.length > 1e-4 else up
                                q_delta_w = (_rot_q(right, rf_d) @ _rot_q(side_axis, rs_d) @ _rot_q(tw_ax, tw_d)).normalized()
                            break
                        if bn == rig.bones.get(f"{side}_forearm") and has_side_arm[side]:
                            eb_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_arm", float(f), "elbow_bend_delta"), -110.0, 120.0) * w
                            if abs(eb_d) > 1e-4:
                                r_curr_w = (arm_w @ pb.matrix).to_3x3().to_quaternion().normalized()
                                q_from_rest = (r_curr_w @ rest_q_w[bn].inverted()).normalized()
                                elb_rest = rig.elbow_axis_rest_l if side == "left" else rig.elbow_axis_rest_r
                                elb_live = (q_from_rest @ elb_rest).normalized()
                                q_delta_w = _rot_q(elb_live, eb_d)
                            break
                        if bn == rig.bones.get(f"{side}_hand") and has_side_arm[side]:
                            wb_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_arm", float(f), "wrist_bend_delta"), -70.0, 70.0) * w
                            wt_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_arm", float(f), "wrist_twist_delta"), -80.0, 80.0) * w
                            if abs(wb_d) > 1e-4 or abs(wt_d) > 1e-4:
                                r_curr_w = (arm_w @ pb.matrix).to_3x3().to_quaternion().normalized()
                                q_from_rest = (r_curr_w @ rest_q_w[bn].inverted()).normalized()
                                wr_rest = rig.wrist_flex_axis_rest_l if side == "left" else rig.wrist_flex_axis_rest_r
                                wr_live = (q_from_rest @ wr_rest).normalized()
                                hand_dir = (arm_w @ pb.tail) - (arm_w @ pb.head)
                                roll_ax = hand_dir.normalized() if hand_dir.length > 1e-4 else fwd
                                q_delta_w = (_rot_q(wr_live, wb_d) @ _rot_q(roll_ax, wt_d)).normalized()
                            break
                        if bn == rig.bones.get(f"{side}_upleg") and has_side_leg[side]:
                            sf_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_leg", float(f), "swing_front_delta"), -80.0, 100.0) * w
                            ss_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_leg", float(f), "spread_side_delta"), -45.0, 70.0) * w
                            to_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_leg", float(f), "turn_out_delta"), -50.0, 50.0) * w
                            if abs(sf_d) > 1e-4 or abs(ss_d) > 1e-4 or abs(to_d) > 1e-4:
                                to_ax = up if side == "left" else -up
                                q_delta_w = (_rot_q(right, sf_d) @ _rot_q(side_axis, ss_d) @ _rot_q(to_ax, to_d)).normalized()
                            break
                        if bn == rig.bones.get(f"{side}_leg") and has_side_leg[side]:
                            kb_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_leg", float(f), "knee_bend_delta"), -100.0, 110.0) * w
                            if abs(kb_d) > 1e-4:
                                r_curr_w = (arm_w @ pb.matrix).to_3x3().to_quaternion().normalized()
                                q_from_rest = (r_curr_w @ rest_q_w[bn].inverted()).normalized()
                                knee_live = (q_from_rest @ rig.left).normalized()
                                q_delta_w = _rot_q(knee_live, kb_d)
                            break
                        if bn == rig.bones.get(f"{side}_foot") and has_side_leg[side]:
                            fp_d = _clamp(_interp_scalar_kfs(kfs, f"{side}_leg", float(f), "foot_pitch_delta"), -50.0, 50.0) * w
                            if abs(fp_d) > 1e-4:
                                r_curr_w = (arm_w @ pb.matrix).to_3x3().to_quaternion().normalized()
                                q_from_rest = (r_curr_w @ rest_q_w[bn].inverted()).normalized()
                                foot_ax = (q_from_rest @ rig.right).normalized()
                                q_delta_w = _rot_q(foot_ax, fp_d)
                            break

            # 3. Direct custom bone world Euler delta (for non-humanoid rigs or exact bone tweaks)
            if bn in custom_bone_names:
                rx, ry, rz = _interp_vec3_kfs(kfs, "bone_deltas", float(f), bn)
                if abs(rx) > 1e-4 or abs(ry) > 1e-4 or abs(rz) > 1e-4:
                    q_custom = Euler(
                        (math.radians(rx * w), math.radians(ry * w), math.radians(rz * w)),
                        "XYZ",
                    ).to_quaternion().normalized()
                    q_delta_w = q_custom if q_delta_w is None else (q_custom @ q_delta_w).normalized()

            if q_delta_w is not None and q_delta_w.angle > 1e-5:
                q_new = _compose_world_delta_onto_pb(arm_obj, pb, q_delta_w)
                row_quats[bn] = q_new
                # Apply temporarily in memory so children evaluate relative to the updated parent!
                if pb.rotation_mode == "QUATERNION":
                    pb.rotation_quaternion = q_new
                elif pb.rotation_mode == "AXIS_ANGLE":
                    ax, ang = q_new.to_axis_angle()
                    pb.rotation_axis_angle = (ang, ax.x, ax.y, ax.z)
                else:
                    pb.rotation_euler = q_new.to_euler(pb.rotation_mode)
                context.view_layer.update()
            else:
                row_quats[bn] = q_orig

        baked_rot_rows.append((f, row_quats))

    # Pass 2: Bake modified frames cleanly with quaternion continuity
    prev_q: Dict[str, Any] = {}
    prev_e: Dict[str, Any] = {}
    for f, row_quats in baked_rot_rows:
        for bn, q_new in row_quats.items():
            pb = arm_obj.pose.bones[bn]
            prev_q[bn] = _set_and_key_pb_quat(pb, q_new, float(f), prev_q.get(bn), prev_e)

    if active_hips_loc and hips_pb is not None:
        for f, loc_new in baked_loc_rows:
            hips_pb.location = loc_new
            hips_pb.keyframe_insert(data_path="location", frame=float(f))

    for fc in get_fcurves_for_id(arm_obj):
        try:
            fc.update()
        except Exception:
            pass

    scene.frame_set(orig_frame)
    context.view_layer.update()
    tag_animation_areas_redraw(context)

    report.frames_modified = len(frames)
    report.bones_modified = len(ordered_bones) + (1 if (active_hips_loc and hips_name not in ordered_bones) else 0)
    report.summary = (
        f"AI 局部骨骼精修完成：{report.bones_modified} 根骨骼 × {len(frames)} 帧"
        f"（遮罩: {eff_mask}，首尾过渡 {eff_fade} 帧，其余骨骼 100% 保留原动捕）。"
    )
    return report

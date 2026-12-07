"""Seamless Multi-Clip Motion Retargeter, Root-Motion Aligner & C2 Transition Stitcher.

Designed to solve the real-world Blender + FlowHMR / HY-Motion / Mixamo workflow pain points:
1. Imports FBX/BVH clips cleanly WITHOUT duplicating your character mesh or armature.
2. Rest-pose-invariant 3D cross-rig retargeting (`Q_joint_w`) — immune to bone roll differences
   between FlowHMR/Mixamo/HY-Motion templates and Tripo/custom characters.
3. Automatic hip-height & stride ratio scaling (e.g., 1.75m FlowHMR -> 1.01m Thanos).
4. Automatic Root-Motion Chaining: aligns each clip's starting world (X, Y) position and
   facing Yaw angle to the EXACT ending position & heading of the previous clip (zero manual
   location keyframing, zero teleporting back to origin!).
5. C2 Quintic Smoothstep (`6u^5 - 15u^4 + 10u^3`) cross-fade or non-destructive transition
   bridge across ALL bones (including fingers!) with shortest-path quaternion continuity and
   optional floor-contact seam grounding.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .compat import get_fcurves_for_id, remove_keyframes_in_range, tag_animation_areas_redraw


# ==============================================================================
# Exact Tencent HY-Motion 1.0 / SMPL-H 52-Joint Skeleton Definition
# (Matches `hymotion/utils/smplh2woodfbx.py` & `j_template.bin` verbatim)
# ==============================================================================
SMPLH_JOINT_NAMES: Tuple[str, ...] = (
    "Pelvis", "L_Hip", "R_Hip", "Spine1",
    "L_Knee", "R_Knee", "Spine2",
    "L_Ankle", "R_Ankle", "Spine3",
    "L_Foot", "R_Foot", "Neck", "L_Collar", "R_Collar", "Head",
    "L_Shoulder", "R_Shoulder", "L_Elbow", "R_Elbow",
    "L_Wrist", "R_Wrist",
    "L_Index1", "L_Index2", "L_Index3",
    "L_Middle1", "L_Middle2", "L_Middle3",
    "L_Pinky1", "L_Pinky2", "L_Pinky3",
    "L_Ring1", "L_Ring2", "L_Ring3",
    "L_Thumb1", "L_Thumb2", "L_Thumb3",
    "R_Index1", "R_Index2", "R_Index3",
    "R_Middle1", "R_Middle2", "R_Middle3",
    "R_Pinky1", "R_Pinky2", "R_Pinky3",
    "R_Ring1", "R_Ring2", "R_Ring3",
    "R_Thumb1", "R_Thumb2", "R_Thumb3",
)

SMPLH_PARENTS: Tuple[int, ...] = (
    -1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19,
    20, 22, 23, 20, 25, 26, 20, 28, 29, 20, 31, 32, 20, 34, 35,
    21, 37, 38, 21, 40, 41, 21, 43, 44, 21, 46, 47, 21, 49, 50,
)

# Exact 22 body rest joint positions in SMPL-H Y-up, +Z-forward, +X-left meters (from `j_template.bin`)
SMPLH_J_TEMPLATE_BODY: Tuple[Tuple[float, float, float], ...] = (
    (-0.0018, -0.1908,  0.0282),  # 0  Pelvis
    ( 0.0806, -0.2808,  0.0251),  # 1  L_Hip
    (-0.0806, -0.2808,  0.0251),  # 2  R_Hip
    ( 0.0000, -0.0966,  0.0317),  # 3  Spine1
    ( 0.0998, -0.6581,  0.0147),  # 4  L_Knee
    (-0.0979, -0.6582,  0.0147),  # 5  R_Knee
    ( 0.0000,  0.0260,  0.0292),  # 6  Spine2
    ( 0.1011, -1.0562, -0.0375),  # 7  L_Ankle
    (-0.0970, -1.0563, -0.0375),  # 8  R_Ankle
    ( 0.0000,  0.1062,  0.0050),  # 9  Spine3
    ( 0.1136, -1.1279,  0.1052),  # 10 L_Foot
    (-0.1092, -1.1280,  0.1052),  # 11 R_Foot
    ( 0.0000,  0.3021, -0.0150),  # 12 Neck
    ( 0.0547,  0.2251, -0.0202),  # 13 L_Collar
    (-0.0547,  0.2251, -0.0202),  # 14 R_Collar
    ( 0.0000,  0.3977, -0.0165),  # 15 Head
    ( 0.1654,  0.2375, -0.0169),  # 16 L_Shoulder (upper arm!)
    (-0.1654,  0.2375, -0.0169),  # 17 R_Shoulder (upper arm!)
    ( 0.4334,  0.2494, -0.0296),  # 18 L_Elbow
    (-0.4334,  0.2494, -0.0296),  # 19 R_Elbow
    ( 0.7025,  0.2534, -0.0427),  # 20 L_Wrist
    (-0.7025,  0.2534, -0.0427),  # 21 R_Wrist
)

# Exact 1-to-1 SMPL-H joint -> Mixamo-style canonical bone key (avoids LeftShoulder/LeftFoot collision!)
SMPLH_IDX_TO_CANONICAL: Dict[int, str] = {
    0: "hips",
    1: "leftupleg",
    2: "rightupleg",
    3: "spine",
    4: "leftleg",
    5: "rightleg",
    6: "spine1",
    7: "leftfoot",
    8: "rightfoot",
    9: "spine2",
    10: "lefttoebase",
    11: "righttoebase",
    12: "neck",
    13: "leftshoulder",
    14: "rightshoulder",
    15: "head",
    16: "leftarm",
    17: "rightarm",
    18: "leftforearm",
    19: "rightforearm",
    20: "lefthand",
    21: "righthand",
    22: "lefthandindex1", 23: "lefthandindex2", 24: "lefthandindex3",
    25: "lefthandmiddle1", 26: "lefthandmiddle2", 27: "lefthandmiddle3",
    28: "lefthandpinky1", 29: "lefthandpinky2", 30: "lefthandpinky3",
    31: "lefthandring1", 32: "lefthandring2", 33: "lefthandring3",
    34: "lefthandthumb1", 35: "lefthandthumb2", 36: "lefthandthumb3",
    37: "righthandindex1", 38: "righthandindex2", 39: "righthandindex3",
    40: "righthandmiddle1", 41: "righthandmiddle2", 42: "righthandmiddle3",
    43: "righthandpinky1", 44: "righthandpinky2", 45: "righthandpinky3",
    46: "righthandring1", 47: "righthandring2", 48: "righthandring3",
    49: "righthandthumb1", 50: "righthandthumb2", 51: "righthandthumb3",
}

# Lowercase SMPL-H wooden-FBX bone name -> canonical key (when an actual HY-Motion FBX is imported)
SMPLH_RAW_KEY_TO_CANONICAL: Dict[str, str] = {
    "pelvis": "hips",
    "lhip": "leftupleg", "lefthip": "leftupleg",
    "rhip": "rightupleg", "righthip": "rightupleg",
    "spine1": "spine", "spine2": "spine1", "spine3": "spine2",
    "lknee": "leftleg", "leftknee": "leftleg",
    "rknee": "rightleg", "rightknee": "rightleg",
    "lankle": "leftfoot", "leftankle": "leftfoot",
    "rankle": "rightfoot", "rightankle": "rightfoot",
    "lfoot": "lefttoebase", "leftfoot": "lefttoebase",
    "rfoot": "righttoebase", "rightfoot": "righttoebase",
    "neck": "neck", "head": "head",
    "lcollar": "leftshoulder", "leftcollar": "leftshoulder",
    "rcollar": "rightshoulder", "rightcollar": "rightshoulder",
    "lshoulder": "leftarm", "leftshoulder": "leftarm",
    "rshoulder": "rightarm", "rightshoulder": "rightarm",
    "lelbow": "leftforearm", "leftelbow": "leftforearm",
    "relbow": "rightforearm", "rightelbow": "rightforearm",
    "lwrist": "lefthand", "leftwrist": "lefthand",
    "rwrist": "righthand", "rightwrist": "righthand",
}
for _side_short, _side_full in (("l", "left"), ("r", "right")):
    for _finger in ("index", "middle", "pinky", "ring", "thumb"):
        for _seg in ("1", "2", "3"):
            SMPLH_RAW_KEY_TO_CANONICAL[f"{_side_short}{_finger}{_seg}"] = f"{_side_full}hand{_finger}{_seg}"
            SMPLH_RAW_KEY_TO_CANONICAL[f"{_side_full}{_finger}{_seg}"] = f"{_side_full}hand{_finger}{_seg}"

# Rest child indices used to measure SMPL-H bone rest direction vectors for T-pose <-> A-pose calibration
_SMPLH_LIMB_CHILD_IDX: Dict[int, int] = {
    1: 4,    # L_Hip -> L_Knee
    2: 5,    # R_Hip -> R_Knee
    4: 7,    # L_Knee -> L_Ankle
    5: 8,    # R_Knee -> R_Ankle
    16: 18,  # L_Shoulder -> L_Elbow
    17: 19,  # R_Shoulder -> R_Elbow
    18: 20,  # L_Elbow -> L_Wrist
    19: 21,  # R_Elbow -> R_Wrist
}


@dataclass
class ClipSpec:
    filepath: str
    name: str = ""
    trim_start: int = 0  # Offset frames to trim from clip start
    trim_end: int = 0    # Offset frames to trim from clip end
    speed: float = 1.0   # Playback speed multiplier (0.25 .. 3.0)
    blend_frames: int = 16  # Transition duration in frames
    blend_mode: str = "CROSSFADE"  # "CROSSFADE" | "BRIDGE"
    align_position: bool = True
    align_yaw: bool = True
    ground_floor: bool = True


@dataclass
class SampledClipData:
    name: str
    filepath: str
    src_fps: float
    frame_count: int
    # Per-frame sampled data on target rig's space:
    # hips_world_pos[i]: mathutils.Vector (world position relative to clip start XY=0, Z=absolute height above target floor)
    # hips_world_rot[i]: mathutils.Quaternion (total world delta rotation from rest)
    # hips_yaw[i]: float (radians around World +Z)
    # joint_local_quats[bone_name][i]: mathutils.Quaternion (target bone local basis quaternion)
    hips_world_pos: List[Any]
    hips_world_rot: List[Any]
    hips_yaw: List[float]
    joint_local_quats: Dict[str, List[Any]]
    matched_bones: int = 0


@dataclass
class StitchReport:
    clips_stitched: int = 0
    total_frames: int = 0
    frame_start: int = 1
    frame_end: int = 1
    bones_animated: int = 0
    seam_frames: List[int] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


_NS_PREFIX_RE = re.compile(r"^(?:mixamorig\d*:|mixamorig_|armature[|.:/]|bip0*1[_:\s]?|def[-_.]|org[-_.]|mch[-_.])", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _is_smplh_armature(arm_obj) -> bool:
    """Detect whether an Armature uses SMPL-H / HY-Motion naming (`pelvis`, `left_collar`, `left_ankle`, `spine3`)."""
    if not arm_obj or not arm_obj.pose:
        return False
    raw_keys = {_NON_ALNUM_RE.sub("", pb.name.split(":")[-1].lower()) for pb in arm_obj.pose.bones}
    has_collar = bool(raw_keys & {"lcollar", "rcollar", "leftcollar", "rightcollar"})
    has_ankle = bool(raw_keys & {"lankle", "rankle", "leftankle", "rightankle"})
    has_elbow = bool(raw_keys & {"lelbow", "relbow", "leftelbow", "rightelbow"})
    return (has_collar and has_ankle) or (has_collar and has_elbow)


def _normalize_bone_key(name: str, is_smplh: bool = False) -> str:
    """Normalize bone names across Mixamo, FlowHMR, HY-Motion/SMPL-H, and custom rigs."""
    s = name.strip()
    if ":" in s:
        s = s.split(":")[-1]
    s = _NS_PREFIX_RE.sub("", s)
    s = _NON_ALNUM_RE.sub("", s.lower())
    if is_smplh and s in SMPLH_RAW_KEY_TO_CANONICAL:
        return SMPLH_RAW_KEY_TO_CANONICAL[s]
    # Canonical aliases (SMPL-H / UE / Blender `.L`/`.R` -> unified Mixamo-style lowercase key)
    aliases = {
        "pelvis": "hips",
        "root": "hips",
        "hip": "hips",
        "lhip": "leftupleg",
        "rhip": "rightupleg",
        "lefthip": "leftupleg",
        "righthip": "rightupleg",
        "leftthigh": "leftupleg",
        "rightthigh": "rightupleg",
        "thighl": "leftupleg",
        "thighr": "rightupleg",
        "lknee": "leftleg",
        "rknee": "rightleg",
        "leftknee": "leftleg",
        "rightknee": "rightleg",
        "leftshin": "leftleg",
        "rightshin": "rightleg",
        "leftcalf": "leftleg",
        "rightcalf": "rightleg",
        "shinl": "leftleg",
        "shinr": "rightleg",
        "lankle": "leftfoot",
        "rankle": "rightfoot",
        "leftankle": "leftfoot",
        "rightankle": "rightfoot",
        "footl": "leftfoot",
        "footr": "rightfoot",
        "lfoot": "lefttoebase",
        "rfoot": "righttoebase",
        "lefttoe": "lefttoebase",
        "righttoe": "righttoebase",
        "spine01": "spine",
        "spine02": "spine1",
        "spine03": "spine2",
        "chest": "spine1",
        "upperchest": "spine2",
        "lcollar": "leftshoulder",
        "rcollar": "rightshoulder",
        "leftcollar": "leftshoulder",
        "rightcollar": "rightshoulder",
        "leftclavicle": "leftshoulder",
        "rightclavicle": "rightshoulder",
        "lshoulder": "leftarm",
        "rshoulder": "rightarm",
        "leftupperarm": "leftarm",
        "rightupperarm": "rightarm",
        "upperarml": "leftarm",
        "upperarmr": "rightarm",
        "lelbow": "leftforearm",
        "relbow": "rightforearm",
        "leftelbow": "leftforearm",
        "rightelbow": "rightforearm",
        "leftlowerarm": "leftforearm",
        "rightlowerarm": "rightforearm",
        "forearml": "leftforearm",
        "forearmr": "rightforearm",
        "lwrist": "lefthand",
        "rwrist": "righthand",
        "leftwrist": "lefthand",
        "rightwrist": "righthand",
        "handl": "lefthand",
        "handr": "righthand",
    }
    return aliases.get(s, s)


def _quintic_smoothstep(u: float) -> float:
    """C2-continuous quintic smoothstep: zero velocity AND zero acceleration at u=0 and u=1."""
    u = max(0.0, min(1.0, float(u)))
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


def _xy_yaw_quat(from_fwd, to_fwd):
    """Pure world-Z yaw Quaternion rotating horizontal vector `from_fwd` onto `to_fwd`.

    CRITICAL: Never use `Vector.rotation_difference()` for horizontal facing alignment —
    when two XY vectors are 180 deg opposite (e.g. two actors facing each other for a hug),
    Blender picks a diagonal `(0.707, 0, 0.707)` axis and tips the character sideways!
    """
    from mathutils import Quaternion

    a_from = math.atan2(float(from_fwd.y), float(from_fwd.x))
    a_to = math.atan2(float(to_fwd.y), float(to_fwd.x))
    dyaw = math.atan2(math.sin(a_to - a_from), math.cos(a_to - a_from))
    if abs(dyaw) < 1e-4:
        return Quaternion((1.0, 0.0, 0.0, 0.0))
    return Quaternion((0.0, 0.0, 1.0), dyaw).normalized()


def _find_hips_bone_name(arm_obj) -> Optional[str]:
    if not arm_obj or not arm_obj.pose:
        return None
    for pb in arm_obj.pose.bones:
        if _normalize_bone_key(pb.name) == "hips":
            return pb.name
    # Fallback to first root bone
    for pb in arm_obj.pose.bones:
        if pb.parent is None:
            return pb.name
    return arm_obj.pose.bones[0].name if arm_obj.pose.bones else None


def _measure_armature_rest_geometry(arm_obj, hips_name: str) -> Tuple[float, float, Any]:
    """Measure (hips_rest_z, floor_rest_z, forward_xy_unit_vec) of an Armature in rest pose."""
    from mathutils import Vector

    arm_w = arm_obj.matrix_world
    is_smplh = _is_smplh_armature(arm_obj)
    hips_b = arm_obj.data.bones[hips_name]
    hips_z = float((arm_w @ hips_b.head_local).z)

    foot_zs = []
    all_zs = []
    left_arm_p = None
    right_arm_p = None
    foot_fwd = None

    for b in arm_obj.data.bones:
        hw = arm_w @ b.head_local
        tw = arm_w @ b.tail_local
        all_zs.extend([hw.z, tw.z])
        nk = _normalize_bone_key(b.name, is_smplh=is_smplh)
        if nk in {"leftfoot", "rightfoot", "lefttoebase", "righttoebase"}:
            foot_zs.extend([hw.z, tw.z])
            if foot_fwd is None and nk in {"lefttoebase", "righttoebase", "leftfoot", "rightfoot"}:
                d = tw - hw
                d.z = 0.0
                if d.length > 1e-3:
                    foot_fwd = d.normalized()
        elif nk == "leftarm":
            left_arm_p = tw
        elif nk == "rightarm":
            right_arm_p = tw

    floor_z = min(foot_zs) if foot_zs else min(all_zs)

    forward = Vector((0.0, -1.0, 0.0))
    if left_arm_p is not None and right_arm_p is not None:
        lv = left_arm_p - right_arm_p
        lv.z = 0.0
        if lv.length > 1e-4:
            lv.normalize()
            forward = lv.cross(Vector((0.0, 0.0, 1.0))).normalized()
    if foot_fwd is not None and foot_fwd.dot(forward) < 0.0:
        forward = -forward

    return hips_z, floor_z, forward


def _compute_heading_yaw(rot_q, rest_forward) -> float:
    """Compute horizontal heading yaw (radians around World +Z) of a rotated forward vector."""
    fwd = rot_q @ rest_forward
    return math.atan2(float(fwd.y), float(fwd.x))


def _wrap_angle_rad(a: float) -> float:
    while a > math.pi:
        a -= 2.0 * math.pi
    while a < -math.pi:
        a += 2.0 * math.pi
    return a


def _slerp_compat(q_a, q_b, t: float):
    qb = q_b.copy()
    if q_a.dot(qb) < 0.0:
        qb.negate()
    return q_a.slerp(qb, t).normalized()


def _axis_angle_to_quat(aa: Sequence[float]):
    """Convert a 3-element SMPL-H axis-angle vector (radians) to a `mathutils.Quaternion`."""
    from mathutils import Quaternion, Vector

    v = Vector((float(aa[0]), float(aa[1]), float(aa[2])))
    angle = v.length
    if angle < 1e-6:
        return Quaternion((1.0, 0.0, 0.0, 0.0))
    return Quaternion(v / angle, angle).normalized()


def scan_motion_library(folder_path: str) -> List[Dict[str, Any]]:
    """Recursively scan a folder for `.hymotion.json`, `.fbx`, and `.bvh` motion clips.

    Prioritizes HY-Motion generated clips and FlowHMR `exports/*.fbx` ahead of raw `motion.fbx`.
    """
    root = Path(folder_path)
    if not root.exists() or not root.is_dir():
        return []

    found: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    for ext in ("*.hymotion.json", "*.fbx", "*.bvh"):
        for p in sorted(root.rglob(ext)):
            if not p.is_file():
                continue
            rp = str(p.resolve())
            if rp in seen:
                continue
            seen.add(rp)

            parts = p.parts
            label = p.stem
            priority = 1
            if p.name.lower().endswith(".hymotion.json"):
                title = p.name[: -len(".hymotion.json")]
                try:
                    # Peek small metadata title without reading huge strings if possible
                    head_txt = p.read_text(encoding="utf-8", errors="replace")[:600]
                    mt = re.search(r'"title"\s*:\s*"([^"]+)"', head_txt)
                    if mt and mt.group(1).strip():
                        title = mt.group(1).strip()
                except Exception:
                    pass
                label = f"[HY-Motion] {title}"
                priority = 0
            elif p.name.lower().startswith("flowhmr_") and p.suffix.lower() == ".fbx":
                label = f"[FlowHMR-MCP] {p.stem[8:36]}"
                priority = 0
            elif "exports" in parts:
                idx = parts.index("exports")
                job_name = parts[idx - 1] if idx > 0 else ""
                short_preset = p.stem[:24]
                label = f"[FlowHMR导出] {job_name} / {short_preset}" if job_name else p.stem
                priority = 0
            elif p.name.lower() == "motion.fbx" and len(parts) >= 2:
                label = f"[FlowHMR原始] {parts[-2]}"
                priority = 2

            found.append(
                {
                    "name": label,
                    "filepath": rp,
                    "size_kb": round(p.stat().st_size / 1024.0, 1),
                    "priority": priority,
                }
            )

    found.sort(key=lambda item: (item["priority"], item["name"]))
    return found


def _import_clip_armature_isolated(context, filepath: str) -> Tuple[Optional[Any], List[Any], List[Any]]:
    """Import an FBX or BVH file and return `(imported_armature, all_new_objects, new_actions)`.

    Caller MUST clean up `all_new_objects` & `new_actions` after sampling so the user's scene stays spotless!
    """
    import bpy

    prev_objs = set(bpy.data.objects)
    prev_acts = set(bpy.data.actions)

    ext = Path(filepath).suffix.lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=filepath, use_anim=True, ignore_leaf_bones=False)
    elif ext == ".bvh":
        bpy.ops.import_anim.bvh(filepath=filepath)
    else:
        raise RuntimeError(f"不支持的动作文件格式: {ext}（仅支持 .fbx / .bvh）")

    new_objs = [o for o in bpy.data.objects if o not in prev_objs]
    new_acts = [a for a in bpy.data.actions if a not in prev_acts]

    # Pick the imported Armature that has animation data (or the largest bone count)
    arm_candidates = [o for o in new_objs if o.type == "ARMATURE"]
    if not arm_candidates:
        return None, new_objs, new_acts

    arm_candidates.sort(
        key=lambda o: (
            1 if (o.animation_data and o.animation_data.action) else 0,
            len(o.pose.bones) if o.pose else 0,
        ),
        reverse=True,
    )
    return arm_candidates[0], new_objs, new_acts


def _cleanup_imported_data(new_objs: List[Any], new_acts: List[Any]) -> None:
    """Remove all temporary objects, meshes, armatures, and actions created during clip sampling."""
    import bpy

    datas_to_remove = []
    for obj in new_objs:
        if obj and obj.name in bpy.data.objects:
            if getattr(obj, "data", None) is not None:
                datas_to_remove.append((obj.type, obj.data))
            bpy.data.objects.remove(obj, do_unlink=True)

    for dtype, data_block in datas_to_remove:
        try:
            if getattr(data_block, "users", 1) == 0:
                if dtype == "MESH" and data_block.name in bpy.data.meshes:
                    bpy.data.meshes.remove(data_block)
                elif dtype == "ARMATURE" and data_block.name in bpy.data.armatures:
                    bpy.data.armatures.remove(data_block)
        except Exception:
            pass

    for act in new_acts:
        try:
            if act and act.name in bpy.data.actions and act.users == 0:
                bpy.data.actions.remove(act)
        except Exception:
            pass


def _sample_hymotion_json_onto_target_rig(
    context,
    target_arm,
    clip: ClipSpec,
    warnings: List[str],
    arm_spread_deg: float = 0.0,
) -> Optional[SampledClipData]:
    """Directly retarget a compact HY-Motion 1.0 `.hymotion.json` SMPL-H clip onto `target_arm`.

    Zero temporary scene objects, zero FBX import overhead (<0.05s per clip!), exact SMPL-H
    Y-up/+Z-forward -> Blender Z-up/-Y-forward basis transform, exact 22-joint FK floor
    calibration, and automatic T-pose <-> A-pose calibration across arms, hands, legs, and fingers.
    """
    from mathutils import Quaternion, Vector

    fp = Path(clip.filepath)
    try:
        doc = json.loads(fp.read_text(encoding="utf-8"))
    except Exception as exc:
        warnings.append(f"读取 HY-Motion 文件失败 `{fp.name}`: {exc}")
        return None

    frames = doc.get("frames")
    if not isinstance(frames, list) or len(frames) < 2:
        warnings.append(f"HY-Motion 文件 `{fp.name}` 缺少有效动作帧，已跳过。")
        return None

    tgt_hips_name = _find_hips_bone_name(target_arm)
    if not tgt_hips_name:
        raise RuntimeError(f"目标骨架 `{target_arm.name}` 没有可识别的根骨骼。")

    tgt_hips_z, tgt_floor_z, tgt_forward = _measure_armature_rest_geometry(target_arm, tgt_hips_name)
    tgt_arm_w = target_arm.matrix_world
    tgt_is_smplh = _is_smplh_armature(target_arm)

    tgt_key_to_name: Dict[str, str] = {}
    tgt_rest_q: Dict[str, Quaternion] = {}
    for pb in target_arm.pose.bones:
        nk = _normalize_bone_key(pb.name, is_smplh=tgt_is_smplh)
        if nk not in tgt_key_to_name:
            tgt_key_to_name[nk] = pb.name
        tgt_rest_q[pb.name] = (tgt_arm_w @ pb.bone.matrix_local).to_3x3().to_quaternion().normalized()

    # Exact SMPL-H (Y-up, +Z-forward, +X-left) -> Blender (Z-up, -Y-forward, +X-left) rotation
    q_smpl_to_b = Quaternion((1.0, 0.0, 0.0), math.pi / 2.0).normalized()
    q_smpl_to_b_inv = q_smpl_to_b.inverted()
    src_forward_b = Vector((0.0, -1.0, 0.0))

    q_rest_facing_align = _xy_yaw_quat(src_forward_b, tgt_forward)
    q_rest_facing_align_inv = q_rest_facing_align.inverted()

    # Match all 52 SMPL-H indices -> target armature bone names
    matched_idx_to_tgt: Dict[int, str] = {}
    rest_pose_align_q: Dict[str, Quaternion] = {}
    j_tpl_vecs = [Vector(p) for p in SMPLH_J_TEMPLATE_BODY]

    for j_idx, canon_key in SMPLH_IDX_TO_CANONICAL.items():
        tname = tgt_key_to_name.get(canon_key)
        if not tname:
            continue
        matched_idx_to_tgt[j_idx] = tname

        # T-pose <-> A-pose limb & hand direction calibration
        d_src_smpl: Optional[Vector] = None
        if j_idx in _SMPLH_LIMB_CHILD_IDX:
            c_idx = _SMPLH_LIMB_CHILD_IDX[j_idx]
            d_src_smpl = j_tpl_vecs[c_idx] - j_tpl_vecs[j_idx]
        elif j_idx == 20:  # L_Wrist -> extends +X in SMPL-H T-pose
            d_src_smpl = Vector((1.0, 0.0, 0.0))
        elif j_idx == 21:  # R_Wrist -> extends -X in SMPL-H T-pose
            d_src_smpl = Vector((-1.0, 0.0, 0.0))

        if d_src_smpl is not None and d_src_smpl.length > 1e-4:
            d_tgt = (tgt_arm_w @ target_arm.data.bones[tname].tail_local) - (
                tgt_arm_w @ target_arm.data.bones[tname].head_local
            )
            if d_tgt.length > 1e-4:
                d_src_b = (q_rest_facing_align @ (q_smpl_to_b @ d_src_smpl.normalized())).normalized()
                q_cal = d_tgt.normalized().rotation_difference(d_src_b).normalized()
                if q_cal.angle < math.radians(55.0):
                    rest_pose_align_q[tname] = q_cal

    # Propagate hand A-pose tilt to matched finger bones so knuckles stay aligned with the palm!
    lh_cal = rest_pose_align_q.get(matched_idx_to_tgt.get(20, ""))
    rh_cal = rest_pose_align_q.get(matched_idx_to_tgt.get(21, ""))
    for j_idx, tname in matched_idx_to_tgt.items():
        if 22 <= j_idx <= 36 and lh_cal is not None:
            rest_pose_align_q[tname] = lh_cal
        elif 37 <= j_idx <= 51 and rh_cal is not None:
            rest_pose_align_q[tname] = rh_cal

    if 0 not in matched_idx_to_tgt or len(matched_idx_to_tgt) < 5:
        warnings.append(f"HY-Motion 文件 `{fp.name}` 与目标骨架 `{target_arm.name}` 匹配骨骼过少（{len(matched_idx_to_tgt)}），已跳过。")
        return None

    # Pre-decode raw SMPL-H frame quaternions & translations
    n_raw = len(frames)
    f_start = min(n_raw - 1, max(0, int(clip.trim_start)))
    f_end = max(f_start, n_raw - 1 - max(0, int(clip.trim_end)))
    raw_len = max(1, f_end - f_start + 1)

    src_fps = max(1.0, float(doc.get("fps", 30.0)))
    scene_fps = max(1.0, float(context.scene.render.fps))
    speed = max(0.2, min(4.0, float(clip.speed or 1.0)))
    out_len = max(2, int(round(raw_len * (scene_fps / src_fps) / speed)))

    id_q = Quaternion((1.0, 0.0, 0.0, 0.0))

    def _decode_frame_local(fr: Dict[str, Any]) -> Tuple[Vector, List[Quaternion]]:
        th_raw = fr.get("Th") or [0.0, 0.0, 0.0]
        rh_raw = fr.get("Rh") or [0.0, 0.0, 0.0]
        poses_raw = fr.get("poses") or []
        poses_offset = -3 if len(poses_raw) == 69 else 0

        th_v = Vector((float(th_raw[0]), float(th_raw[1]), float(th_raw[2])))
        quats = [id_q.copy() for _ in range(52)]
        quats[0] = _axis_angle_to_quat(rh_raw)
        for j in range(1, 52):
            si = poses_offset + 3 * j
            if 0 <= si and si + 2 < len(poses_raw):
                quats[j] = _axis_angle_to_quat((poses_raw[si], poses_raw[si + 1], poses_raw[si + 2]))
        return th_v, quats

    decoded_frames = [_decode_frame_local(frames[idx]) for idx in range(f_start, f_end + 1)]
    rel_offsets_body = [j_tpl_vecs[0]] + [
        j_tpl_vecs[j] - j_tpl_vecs[SMPLH_PARENTS[j]] for j in range(1, 22)
    ]

    # Measure true source floor Y across clip using exact 22-joint SMPL-H FK on ALL ground-contact limbs
    # (feet, ankles, knees, AND wrists — so hand-supported / inverted / airborne acrobatic clips are NEVER
    # dragged down by their airborne feet!)
    support_min_ys: List[float] = []
    for th_v, q_locals in decoded_frames:
        qw = [q_locals[0]]
        pos = [th_v + rel_offsets_body[0]]
        for j in range(1, 22):
            p = SMPLH_PARENTS[j]
            qw.append((qw[p] @ q_locals[j]).normalized())
            pos.append(pos[p] + (qw[p] @ rel_offsets_body[j]))
        support_min_ys.append(
            min(pos[4].y, pos[5].y, pos[7].y, pos[8].y, pos[10].y, pos[11].y, pos[20].y, pos[21].y)
        )

    support_min_ys_sorted = sorted(support_min_ys)
    # 5th percentile avoids single-frame outlier dips; cap at 0.05m so purely airborne clips keep true airtime!
    p05_idx = min(len(support_min_ys_sorted) - 1, max(0, int(len(support_min_ys_sorted) * 0.05)))
    src_floor_y = min(support_min_ys_sorted[p05_idx], 0.05)

    src_hips_height_above_floor = max(0.15, float(SMPLH_J_TEMPLATE_BODY[0][1] - SMPLH_J_TEMPLATE_BODY[10][1]))
    tgt_hips_height_above_floor = max(0.15, tgt_hips_z - tgt_floor_z)
    stride_scale = tgt_hips_height_above_floor / src_hips_height_above_floor

    q_arm_spread_l = Quaternion(tgt_forward, math.radians(arm_spread_deg)).normalized() if abs(arm_spread_deg) > 1e-3 else id_q
    q_arm_spread_r = Quaternion(-tgt_forward, math.radians(arm_spread_deg)).normalized() if abs(arm_spread_deg) > 1e-3 else id_q

    hips_world_pos: List[Vector] = []
    hips_world_rot: List[Quaternion] = []
    hips_yaw: List[float] = []
    matched_child_items = [(j_idx, tname) for j_idx, tname in matched_idx_to_tgt.items() if tname != tgt_hips_name]
    joint_local_quats: Dict[str, List[Quaternion]] = {tname: [] for _, tname in matched_child_items}

    first_src_xy: Optional[Tuple[float, float]] = None
    max_dec_idx = len(decoded_frames) - 1

    for i in range(out_len):
        t_norm = i / float(max(1, out_len - 1))
        src_f = t_norm * max_dec_idx
        f0 = int(math.floor(src_f))
        f1 = min(max_dec_idx, f0 + 1)
        alpha = max(0.0, min(1.0, src_f - f0))

        th0, ql0 = decoded_frames[f0]
        if f1 == f0 or alpha < 1e-5:
            th_now = th0
            ql_now = ql0
        else:
            th1, ql1 = decoded_frames[f1]
            th_now = th0.lerp(th1, alpha)
            ql_now = [_slerp_compat(ql0[j], ql1[j], alpha) for j in range(52)]

        # Forward kinematics for all 52 SMPL-H world rotations
        q_smpl_w: List[Quaternion] = [ql_now[0]]
        for j in range(1, 52):
            q_smpl_w.append((q_smpl_w[SMPLH_PARENTS[j]] @ ql_now[j]).normalized())

        # Pelvis world position in SMPL-H -> Blender Z-up
        p_pelvis_smpl = th_now + rel_offsets_body[0]
        p_pelvis_b = q_smpl_to_b @ p_pelvis_smpl

        if first_src_xy is None:
            first_src_xy = (float(p_pelvis_b.x), float(p_pelvis_b.y))

        dx = (float(p_pelvis_b.x) - first_src_xy[0]) * stride_scale
        dy = (float(p_pelvis_b.y) - first_src_xy[1]) * stride_scale
        rel_xy = q_rest_facing_align @ Vector((dx, dy, 0.0))
        hz = (float(p_pelvis_smpl.y) - src_floor_y) * stride_scale + tgt_floor_z

        # Build target world delta goals for every matched bone
        q_tgt_world_goal: Dict[str, Quaternion] = {}
        for j_idx, tname in matched_idx_to_tgt.items():
            qd = (q_smpl_to_b @ q_smpl_w[j_idx] @ q_smpl_to_b_inv).normalized()
            if q_rest_facing_align.angle > 1e-4:
                qd = (q_rest_facing_align @ qd @ q_rest_facing_align_inv).normalized()
            if tname in rest_pose_align_q:
                qd = (qd @ rest_pose_align_q[tname]).normalized()
            q_tgt_world_goal[tname] = qd

        # Optional outward arm spread propagated cleanly down the entire left/right arm chain
        if abs(arm_spread_deg) > 1e-3:
            q_hips_now = q_tgt_world_goal.get(tgt_hips_name, id_q)
            q_sp_l = (q_hips_now @ q_arm_spread_l @ q_hips_now.inverted()).normalized()
            q_sp_r = (q_hips_now @ q_arm_spread_r @ q_hips_now.inverted()).normalized()
            for j_idx, tname in matched_idx_to_tgt.items():
                if j_idx in {16, 18, 20} or (22 <= j_idx <= 36):
                    q_tgt_world_goal[tname] = (q_sp_l @ q_tgt_world_goal[tname]).normalized()
                elif j_idx in {17, 19, 21} or (37 <= j_idx <= 51):
                    q_tgt_world_goal[tname] = (q_sp_r @ q_tgt_world_goal[tname]).normalized()

        q_hips = q_tgt_world_goal[tgt_hips_name]
        hips_world_pos.append(Vector((rel_xy.x, rel_xy.y, hz)))
        hips_world_rot.append(q_hips)
        hips_yaw.append(_compute_heading_yaw(q_hips, tgt_forward))

        # Roll-invariant target local quaternion for every non-root matched bone
        for _j_idx, tname in matched_child_items:
            tpb = target_arm.pose.bones[tname]
            parent_q_w = id_q
            anc = tpb.parent
            while anc is not None:
                if anc.name in q_tgt_world_goal:
                    parent_q_w = q_tgt_world_goal[anc.name]
                    break
                anc = anc.parent
            q_joint_w = (parent_q_w.inverted() @ q_tgt_world_goal[tname]).normalized()
            rt = tgt_rest_q[tname]
            q_local = (rt.inverted() @ q_joint_w @ rt).normalized()
            joint_local_quats[tname].append(q_local)

    return SampledClipData(
        name=clip.name or doc.get("title") or fp.stem,
        filepath=str(fp),
        src_fps=src_fps,
        frame_count=out_len,
        hips_world_pos=hips_world_pos,
        hips_world_rot=hips_world_rot,
        hips_yaw=hips_yaw,
        joint_local_quats=joint_local_quats,
        matched_bones=len(matched_idx_to_tgt),
    )


def sample_clip_onto_target_rig(
    context,
    target_arm,
    clip: ClipSpec,
    warnings: List[str],
    arm_spread_deg: float = 0.0,
) -> Optional[SampledClipData]:
    """Import one FBX/BVH/HY-Motion clip, retarget every frame onto `target_arm`'s bone space, and clean up."""
    import bpy
    from mathutils import Quaternion, Vector

    fp = Path(clip.filepath)
    if not fp.exists():
        warnings.append(f"动作文件不存在，已跳过: {clip.filepath}")
        return None

    # Fast native path for compact `.hymotion.json` SMPL-H motion files!
    if fp.suffix.lower() == ".json":
        return _sample_hymotion_json_onto_target_rig(
            context=context,
            target_arm=target_arm,
            clip=clip,
            warnings=warnings,
            arm_spread_deg=arm_spread_deg,
        )

    tgt_hips_name = _find_hips_bone_name(target_arm)
    if not tgt_hips_name:
        raise RuntimeError(f"目标骨架 `{target_arm.name}` 没有可识别的根骨骼。")

    tgt_hips_z, tgt_floor_z, tgt_forward = _measure_armature_rest_geometry(target_arm, tgt_hips_name)

    # Pre-build target normalized bone map and rest world orientations
    tgt_arm_w = target_arm.matrix_world
    tgt_is_smplh = _is_smplh_armature(target_arm)
    tgt_key_to_name: Dict[str, str] = {}
    tgt_rest_q: Dict[str, Quaternion] = {}
    for pb in target_arm.pose.bones:
        nk = _normalize_bone_key(pb.name, is_smplh=tgt_is_smplh)
        if nk not in tgt_key_to_name:
            tgt_key_to_name[nk] = pb.name
        tgt_rest_q[pb.name] = (tgt_arm_w @ pb.bone.matrix_local).to_3x3().to_quaternion().normalized()

    scene = context.scene
    orig_frame = scene.frame_current
    orig_fps = scene.render.fps

    src_arm, new_objs, new_acts = _import_clip_armature_isolated(context, str(fp))
    try:
        if src_arm is None or not src_arm.animation_data or not src_arm.animation_data.action:
            warnings.append(f"文件 `{fp.name}` 中未找到有效骨架动画，已跳过。")
            return None

        src_is_smplh = _is_smplh_armature(src_arm)
        act = src_arm.animation_data.action
        f_min = int(math.floor(act.frame_range[0]))
        f_max = int(math.ceil(act.frame_range[1]))
        # FlowHMR sometimes exports a reference T-pose at frame -1; start at >= 0 if frame 0 exists
        if f_min < 0 and f_max >= 1:
            f_min = 0

        f_start = min(f_max, f_min + max(0, int(clip.trim_start)))
        f_end = max(f_start, f_max - max(0, int(clip.trim_end)))
        raw_len = max(1, f_end - f_start + 1)

        speed = max(0.2, min(4.0, float(clip.speed or 1.0)))
        out_len = max(2, int(round(raw_len / speed)))

        src_hips_name = _find_hips_bone_name(src_arm)
        if not src_hips_name:
            warnings.append(f"文件 `{fp.name}` 未找到根骨骼，已跳过。")
            return None

        src_hips_z, src_floor_z, src_forward = _measure_armature_rest_geometry(src_arm, src_hips_name)
        src_hips_height_above_floor = max(0.15, src_hips_z - src_floor_z)
        tgt_hips_height_above_floor = max(0.15, tgt_hips_z - tgt_floor_z)
        stride_scale = tgt_hips_height_above_floor / src_hips_height_above_floor

        # Match source bones -> target bones and measure rest-pose calibration (T-pose vs A-pose!)
        src_arm_w = src_arm.matrix_world
        matched_pairs: List[Tuple[str, str]] = []  # (src_bone_name, tgt_bone_name)
        src_rest_q: Dict[str, Quaternion] = {}
        rest_pose_align_q: Dict[str, Quaternion] = {}

        # Frame alignment rotation if source and target face different world axes in rest pose
        q_rest_facing_align = _xy_yaw_quat(src_forward, tgt_forward)

        # Calibrate limb rest direction differences (e.g. FlowHMR/HY-Motion 0° T-pose vs Tripo 25° A-pose)
        calibrate_limb_keys = {
            "leftarm", "rightarm", "leftforearm", "rightforearm",
            "lefthand", "righthand",
            "leftupleg", "rightupleg", "leftleg", "rightleg",
        }

        for spb in src_arm.pose.bones:
            if not src_is_smplh and spb.name in target_arm.pose.bones:
                tname = spb.name
            else:
                tname = tgt_key_to_name.get(_normalize_bone_key(spb.name, is_smplh=src_is_smplh))
            if tname:
                matched_pairs.append((spb.name, tname))
                src_rest_q[spb.name] = (src_arm_w @ spb.bone.matrix_local).to_3x3().to_quaternion().normalized()
                nk = _normalize_bone_key(tname, is_smplh=tgt_is_smplh)
                if nk in calibrate_limb_keys:
                    d_src = (src_arm_w @ spb.bone.tail_local) - (src_arm_w @ spb.bone.head_local)
                    d_tgt = (tgt_arm_w @ target_arm.data.bones[tname].tail_local) - (tgt_arm_w @ target_arm.data.bones[tname].head_local)
                    if d_src.length > 1e-4 and d_tgt.length > 1e-4:
                        d_src_n = (q_rest_facing_align @ d_src.normalized()).normalized()
                        d_tgt_n = d_tgt.normalized()
                        q_cal = d_tgt_n.rotation_difference(d_src_n).normalized()
                        # Only apply reasonable rest pose calibration (< 55 deg)
                        if q_cal.angle < math.radians(55.0):
                            rest_pose_align_q[tname] = q_cal

        if not matched_pairs:
            warnings.append(f"文件 `{fp.name}` 与目标骨架 `{target_arm.name}` 没有匹配到任何骨骼。")
            return None

        tgt_to_src = {t: s for s, t in matched_pairs}

        hips_world_pos: List[Vector] = []
        hips_world_rot: List[Quaternion] = []
        hips_yaw: List[float] = []
        joint_local_quats: Dict[str, List[Quaternion]] = {t: [] for _, t in matched_pairs if t != tgt_hips_name}

        # Optional outward arm spread for bulky armored characters (e.g. Thanos armor clearance)
        q_arm_spread_l = Quaternion(tgt_forward, math.radians(arm_spread_deg)).normalized() if abs(arm_spread_deg) > 1e-3 else Quaternion((1, 0, 0, 0))
        q_arm_spread_r = Quaternion(-tgt_forward, math.radians(arm_spread_deg)).normalized() if abs(arm_spread_deg) > 1e-3 else Quaternion((1, 0, 0, 0))

        first_src_xy: Optional[Tuple[float, float]] = None

        for i in range(out_len):
            t_norm = i / float(max(1, out_len - 1))
            src_f = f_start + t_norm * (f_end - f_start)
            f_int = int(math.floor(src_f))
            sub = max(0.0, min(0.9999, src_f - f_int))
            scene.frame_set(f_int, subframe=sub)
            context.view_layer.update()

            # Compute world delta rotation Q_delta_w(s) = R_pose_w(s) @ R_rest_w(s)^-1 for all matched source bones
            q_tgt_world_goal: Dict[str, Quaternion] = {}
            for sname, tname in matched_pairs:
                spb = src_arm.pose.bones[sname]
                r_pose_w = (src_arm_w @ spb.matrix).to_3x3().to_quaternion().normalized()
                qd = (r_pose_w @ src_rest_q[sname].inverted()).normalized()
                if q_rest_facing_align.angle > 1e-4:
                    qd = (q_rest_facing_align @ qd @ q_rest_facing_align.inverted()).normalized()
                # Apply T-pose <-> A-pose rest calibration so arms/legs match true world direction!
                if tname in rest_pose_align_q:
                    qd = (qd @ rest_pose_align_q[tname]).normalized()
                q_tgt_world_goal[tname] = qd

            # Apply optional outward arm spread in character's current torso heading frame (for bulky armor)
            if abs(arm_spread_deg) > 1e-3:
                q_hips_now = q_tgt_world_goal.get(tgt_hips_name, Quaternion((1.0, 0.0, 0.0, 0.0)))
                q_sp_l = (q_hips_now @ q_arm_spread_l @ q_hips_now.inverted()).normalized()
                q_sp_r = (q_hips_now @ q_arm_spread_r @ q_hips_now.inverted()).normalized()
                for _sname, tname in matched_pairs:
                    nk = _normalize_bone_key(tname, is_smplh=tgt_is_smplh)
                    if nk in {"leftarm", "leftforearm", "lefthand"} or nk.startswith("lefthand"):
                        q_tgt_world_goal[tname] = (q_sp_l @ q_tgt_world_goal[tname]).normalized()
                    elif nk in {"rightarm", "rightforearm", "righthand"} or nk.startswith("righthand"):
                        q_tgt_world_goal[tname] = (q_sp_r @ q_tgt_world_goal[tname]).normalized()

            # Sample Hips world position (scaled to target skeleton height, XY zeroed at frame 0)
            src_hips_pb = src_arm.pose.bones[src_hips_name]
            p_src_w = src_arm_w @ src_hips_pb.head
            if first_src_xy is None:
                first_src_xy = (float(p_src_w.x), float(p_src_w.y))

            dx = (float(p_src_w.x) - first_src_xy[0]) * stride_scale
            dy = (float(p_src_w.y) - first_src_xy[1]) * stride_scale
            rel_xy = q_rest_facing_align @ Vector((dx, dy, 0.0))
            hz = (float(p_src_w.z) - src_floor_z) * stride_scale + tgt_floor_z

            q_hips = q_tgt_world_goal[tgt_hips_name]
            hips_world_pos.append(Vector((rel_xy.x, rel_xy.y, hz)))
            hips_world_rot.append(q_hips)
            hips_yaw.append(_compute_heading_yaw(q_hips, tgt_forward))

            # Compute roll-invariant target local quaternion for every non-root matched bone!
            for _sname, tname in matched_pairs:
                if tname == tgt_hips_name:
                    continue
                tpb = target_arm.pose.bones[tname]
                parent_q_w = Quaternion((1.0, 0.0, 0.0, 0.0))
                anc = tpb.parent
                while anc is not None:
                    if anc.name in q_tgt_world_goal:
                        parent_q_w = q_tgt_world_goal[anc.name]
                        break
                    anc = anc.parent

                q_joint_w = (parent_q_w.inverted() @ q_tgt_world_goal[tname]).normalized()
                rt = tgt_rest_q[tname]
                q_local = (rt.inverted() @ q_joint_w @ rt).normalized()
                joint_local_quats[tname].append(q_local)

        return SampledClipData(
            name=clip.name or fp.stem,
            filepath=str(fp),
            src_fps=float(orig_fps),
            frame_count=out_len,
            hips_world_pos=hips_world_pos,
            hips_world_rot=hips_world_rot,
            hips_yaw=hips_yaw,
            joint_local_quats=joint_local_quats,
            matched_bones=len(matched_pairs),
        )
    finally:
        _cleanup_imported_data(new_objs, new_acts)
        try:
            scene.frame_set(orig_frame)
            context.view_layer.update()
        except Exception:
            pass


def stitch_motion_clips(
    context,
    target_arm,
    clips: List[ClipSpec],
    start_frame: int = 1,
    clear_existing: bool = True,
    auto_ground_seams: bool = True,
    keep_start_at_current_pos: bool = False,
    arm_spread_deg: float = 0.0,
) -> StitchReport:
    """Retarget, root-align, C2-blend, and bake a sequence of FBX/BVH clips onto `target_arm`."""
    from mathutils import Quaternion, Vector

    report = StitchReport(frame_start=int(start_frame))
    if not target_arm or target_arm.type != "ARMATURE" or not target_arm.pose:
        raise RuntimeError("请先选中一个有效的人物骨架 (Armature)！")
    if not clips:
        raise RuntimeError("动作拼接队列为空，请先添加至少一个动作片段。")

    tgt_hips_name = _find_hips_bone_name(target_arm)
    if not tgt_hips_name:
        raise RuntimeError(f"骨架 `{target_arm.name}` 未找到根骨骼。")

    tgt_hips_z, tgt_floor_z, tgt_forward = _measure_armature_rest_geometry(target_arm, tgt_hips_name)
    tgt_arm_w = target_arm.matrix_world
    hips_pb = target_arm.pose.bones[tgt_hips_name]
    hips_rest_head_w = tgt_arm_w @ hips_pb.bone.head_local
    hips_space_3x3 = (tgt_arm_w @ hips_pb.bone.matrix_local).to_3x3()
    hips_space_inv = hips_space_3x3.inverted()
    hips_rest_q = hips_space_3x3.to_quaternion().normalized()

    # Step 1: Sample & retarget every clip in isolation (zero character duplication!)
    sampled_list: List[Tuple[ClipSpec, SampledClipData]] = []
    for cspec in clips:
        sdata = sample_clip_onto_target_rig(
            context, target_arm, cspec, report.warnings, arm_spread_deg=arm_spread_deg
        )
        if sdata is not None and sdata.frame_count >= 2:
            sampled_list.append((cspec, sdata))

    if not sampled_list:
        raise RuntimeError("未能从队列中的文件读取到有效动作片段，请检查文件路径和格式。")

    # Collect union of all target non-root bones across all clips
    all_child_bones: List[str] = sorted(
        {bn for _, sd in sampled_list for bn in sd.joint_local_quats.keys()}
    )
    id_q = Quaternion((1.0, 0.0, 0.0, 0.0))

    # Step 2: Assemble unified timeline with Automatic Root-Motion Alignment & C2 Quintic Blending!
    # Timeline arrays indexed by relative frame 0 .. N-1:
    out_hips_pos: List[Vector] = []
    out_hips_rot: List[Quaternion] = []
    out_child_quats: Dict[str, List[Quaternion]] = {bn: [] for bn in all_child_bones}
    seam_intervals: List[Tuple[int, int]] = []  # Relative frame indices needing floor polish

    # Initial world XY origin & heading
    if keep_start_at_current_pos:
        curr_hips_w = tgt_arm_w @ hips_pb.head
        anchor_x, anchor_y = float(curr_hips_w.x), float(curr_hips_w.y)
    else:
        anchor_x, anchor_y = float(hips_rest_head_w.x), float(hips_rest_head_w.y)
    anchor_yaw: Optional[float] = None

    for c_idx, (cspec, sd) in enumerate(sampled_list):
        # Align this clip's root trajectory to previous clip's ending world XY + facing Yaw
        if c_idx == 0:
            clip_anchor_x = anchor_x
            clip_anchor_y = anchor_y
            delta_yaw = 0.0
            blend_len = 0
        else:
            prev_len = len(out_hips_pos)
            blend_len = max(0, int(cspec.blend_frames))
            if cspec.blend_mode == "CROSSFADE":
                blend_len = min(blend_len, prev_len - 1, sd.frame_count - 1)
                ref_idx = prev_len - 1 - blend_len if blend_len > 0 else prev_len - 1
            else:
                ref_idx = prev_len - 1

            ref_pos = out_hips_pos[ref_idx]
            ref_yaw = _compute_heading_yaw(out_hips_rot[ref_idx], tgt_forward)

            clip_anchor_x = float(ref_pos.x) if cspec.align_position else anchor_x
            clip_anchor_y = float(ref_pos.y) if cspec.align_position else anchor_y
            delta_yaw = _wrap_angle_rad(ref_yaw - sd.hips_yaw[0]) if cspec.align_yaw else 0.0

        q_yaw = Quaternion((0.0, 0.0, 1.0), delta_yaw).normalized()

        # Transform Clip k's root trajectory into global stitched timeline space
        aligned_pos: List[Vector] = []
        aligned_rot: List[Quaternion] = []
        for i in range(sd.frame_count):
            p = sd.hips_world_pos[i]
            xy_rot = q_yaw @ Vector((p.x, p.y, 0.0))
            aligned_pos.append(Vector((clip_anchor_x + xy_rot.x, clip_anchor_y + xy_rot.y, p.z)))
            aligned_rot.append((q_yaw @ sd.hips_world_rot[i]).normalized())

        if c_idx == 0:
            out_hips_pos.extend(aligned_pos)
            out_hips_rot.extend(aligned_rot)
            for bn in all_child_bones:
                seq = sd.joint_local_quats.get(bn)
                out_child_quats[bn].extend(seq if seq is not None else [id_q.copy() for _ in range(sd.frame_count)])
        elif cspec.blend_mode == "CROSSFADE" and blend_len > 0:
            # Overlap & C2 quintic smoothstep cross-fade!
            start_ov = len(out_hips_pos) - blend_len
            report.seam_frames.append(int(start_frame) + start_ov + blend_len // 2)
            seam_intervals.append((max(0, start_ov - 2), start_ov + blend_len + 2))

            for k in range(blend_len):
                u = (k + 1) / float(blend_len + 1)
                w = _quintic_smoothstep(u)
                ti = start_ov + k
                out_hips_pos[ti] = out_hips_pos[ti].lerp(aligned_pos[k], w)
                out_hips_rot[ti] = _slerp_compat(out_hips_rot[ti], aligned_rot[k], w)
                for bn in all_child_bones:
                    q_b = sd.joint_local_quats[bn][k] if bn in sd.joint_local_quats else id_q
                    out_child_quats[bn][ti] = _slerp_compat(out_child_quats[bn][ti], q_b, w)

            # Append remainder of Clip k after overlap
            out_hips_pos.extend(aligned_pos[blend_len:])
            out_hips_rot.extend(aligned_rot[blend_len:])
            for bn in all_child_bones:
                seq = sd.joint_local_quats.get(bn)
                rem = seq[blend_len:] if seq is not None else [id_q.copy() for _ in range(sd.frame_count - blend_len)]
                out_child_quats[bn].extend(rem)
        else:
            # Non-destructive C2 quintic transition BRIDGE between Clip A end and Clip B start!
            bridge_len = max(0, int(cspec.blend_frames))
            if bridge_len > 0:
                p_a = out_hips_pos[-1]
                r_a = out_hips_rot[-1]
                p_b = aligned_pos[0]
                r_b = aligned_rot[0]
                b_start_idx = len(out_hips_pos)
                report.seam_frames.append(int(start_frame) + b_start_idx + bridge_len // 2)
                seam_intervals.append((max(0, b_start_idx - 2), b_start_idx + bridge_len + 2))

                for k in range(1, bridge_len + 1):
                    u = k / float(bridge_len + 1)
                    w = _quintic_smoothstep(u)
                    out_hips_pos.append(p_a.lerp(p_b, w))
                    out_hips_rot.append(_slerp_compat(r_a, r_b, w))
                    for bn in all_child_bones:
                        q_a = out_child_quats[bn][-1] if k == 1 else out_child_quats[bn][b_start_idx - 1]
                        q_b = sd.joint_local_quats[bn][0] if bn in sd.joint_local_quats else id_q
                        out_child_quats[bn].append(_slerp_compat(q_a, q_b, w))
            else:
                report.seam_frames.append(int(start_frame) + len(out_hips_pos))

            out_hips_pos.extend(aligned_pos)
            out_hips_rot.extend(aligned_rot)
            for bn in all_child_bones:
                seq = sd.joint_local_quats.get(bn)
                out_child_quats[bn].extend(seq if seq is not None else [id_q.copy() for _ in range(sd.frame_count)])

        report.clips_stitched += 1

    total_frames = len(out_hips_pos)
    frame_end = int(start_frame) + total_frames - 1

    # Step 3: Clear existing keyframes in range if requested & write dense baked keyframes onto target_arm!
    if clear_existing:
        remove_keyframes_in_range(target_arm, start_frame, frame_end)

    prev_hips_local_q: Optional[Quaternion] = None
    prev_child_local_q: Dict[str, Quaternion] = {}

    for i in range(total_frames):
        frame = float(start_frame + i)

        # Hips world pos -> local bone basis location
        world_delta_loc = out_hips_pos[i] - hips_rest_head_w
        hips_pb.location = hips_space_inv @ world_delta_loc
        hips_pb.keyframe_insert(data_path="location", frame=frame)

        # Hips world delta rot -> local bone basis rotation with continuity
        h_local_q = (hips_rest_q.inverted() @ out_hips_rot[i] @ hips_rest_q).normalized()
        if prev_hips_local_q is not None:
            h_local_q.make_compatible(prev_hips_local_q)
        prev_hips_local_q = h_local_q.copy()

        if hips_pb.rotation_mode == "QUATERNION":
            hips_pb.rotation_quaternion = h_local_q
            hips_pb.keyframe_insert(data_path="rotation_quaternion", frame=frame)
        else:
            hips_pb.rotation_euler = h_local_q.to_euler(hips_pb.rotation_mode)
            hips_pb.keyframe_insert(data_path="rotation_euler", frame=frame)

        for bn in all_child_bones:
            pb = target_arm.pose.bones.get(bn)
            if pb is None:
                continue
            q = out_child_quats[bn][i].copy().normalized()
            if bn in prev_child_local_q:
                q.make_compatible(prev_child_local_q[bn])
            prev_child_local_q[bn] = q.copy()

            if pb.rotation_mode == "QUATERNION":
                pb.rotation_quaternion = q
                pb.keyframe_insert(data_path="rotation_quaternion", frame=frame)
            else:
                pb.rotation_euler = q.to_euler(pb.rotation_mode)
                pb.keyframe_insert(data_path="rotation_euler", frame=frame)

    # Step 4: Optional anti-penetration floor grounding around transition seams (feet + hands for floor moves)
    if auto_ground_seams and seam_intervals:
        contact_bones = [
            pb.name for pb in target_arm.pose.bones
            if _normalize_bone_key(pb.name, is_smplh=_is_smplh_armature(target_arm))
            in {"leftfoot", "rightfoot", "lefttoebase", "righttoebase", "lefthand", "righthand"}
        ]
        if contact_bones:
            scene = context.scene
            seam_frames_set: Set[int] = set()
            for a, b in seam_intervals:
                for idx in range(max(0, a), min(total_frames, b + 1)):
                    seam_frames_set.add(idx)

            for idx in sorted(seam_frames_set):
                f = int(start_frame) + idx
                scene.frame_set(f)
                context.view_layer.update()
                min_fz = min(
                    min((tgt_arm_w @ target_arm.pose.bones[bn].head).z, (tgt_arm_w @ target_arm.pose.bones[bn].tail).z)
                    for bn in contact_bones
                )
                # Prevent feet or supporting hands from dipping below floor during transition blend
                if min_fz < tgt_floor_z - 0.002:
                    dz_fix = tgt_floor_z - min_fz
                    curr_w = hips_space_3x3 @ hips_pb.location
                    hips_pb.location = hips_space_inv @ Vector((curr_w.x, curr_w.y, curr_w.z + dz_fix))
                    hips_pb.keyframe_insert(data_path="location", frame=float(f))

    # Set linear/auto-clamped interpolation cleanly on baked curves
    for fc in get_fcurves_for_id(target_arm):
        try:
            fc.update()
        except Exception:
            pass

    context.scene.frame_start = min(context.scene.frame_start, int(start_frame))
    context.scene.frame_end = max(context.scene.frame_end, frame_end)
    context.scene.frame_set(int(start_frame))
    context.view_layer.update()
    tag_animation_areas_redraw(context)

    report.total_frames = total_frames
    report.frame_end = frame_end
    report.bones_animated = len(all_child_bones) + 1
    return report


# ==============================================================================
# v2.3 Multi-Actor Shared-World Interaction Retargeter (Hugs, Duets, Combat!)
# ==============================================================================


@dataclass
class MultiActorSlotSpec:
    target_arm: Any
    filepath: str
    name: str = ""
    arm_spread_deg: float = 0.0
    source_armature_index: int = 0  # Used when multiple actors live inside ONE multi-person FBX file


@dataclass
class MultiActorReport:
    actors_retargeted: int = 0
    total_frames: int = 0
    frame_start: int = 1
    frame_end: int = 1
    min_actor_distance_m: float = 0.0
    warnings: List[str] = field(default_factory=list)


def _import_all_clip_armatures_isolated(context, filepath: str) -> Tuple[List[Any], List[Any], List[Any]]:
    """Import an FBX/BVH and return ALL animated armatures sorted stably by name."""
    import bpy

    prev_objs = set(bpy.data.objects)
    prev_acts = set(bpy.data.actions)

    ext = Path(filepath).suffix.lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=filepath, use_anim=True, ignore_leaf_bones=False)
    elif ext == ".bvh":
        bpy.ops.import_anim.bvh(filepath=filepath)
    else:
        raise RuntimeError(f"不支持的多人动作文件格式: {ext}（支持 .fbx / .bvh / .hymotion.json）")

    new_objs = [o for o in bpy.data.objects if o not in prev_objs]
    new_acts = [a for a in bpy.data.actions if a not in prev_acts]
    arms = [o for o in new_objs if o.type == "ARMATURE"]
    arms.sort(key=lambda o: (0 if (o.animation_data and o.animation_data.action) else 1, o.name))
    return arms, new_objs, new_acts


def _sample_actor_world_trajectory(
    context,
    slot: MultiActorSlotSpec,
    scene_forward_ref,
    warnings: List[str],
) -> Optional[Dict[str, Any]]:
    """Sample one actor's full un-zeroed world root trajectory & roll-invariant joint rotations."""
    from mathutils import Quaternion, Vector

    fp = Path(slot.filepath)
    if not fp.exists():
        warnings.append(f"角色 `{slot.target_arm.name}` 对应的动作文件不存在: {slot.filepath}")
        return None

    target_arm = slot.target_arm
    tgt_hips_name = _find_hips_bone_name(target_arm)
    if not tgt_hips_name:
        warnings.append(f"目标骨架 `{target_arm.name}` 未找到根骨骼，已跳过。")
        return None

    tgt_hips_z, tgt_floor_z, tgt_forward = _measure_armature_rest_geometry(target_arm, tgt_hips_name)
    tgt_hips_height = max(0.15, tgt_hips_z - tgt_floor_z)
    tgt_arm_w = target_arm.matrix_world
    tgt_is_smplh = _is_smplh_armature(target_arm)

    tgt_key_to_name: Dict[str, str] = {}
    tgt_rest_q: Dict[str, Quaternion] = {}
    for pb in target_arm.pose.bones:
        nk = _normalize_bone_key(pb.name, is_smplh=tgt_is_smplh)
        if nk not in tgt_key_to_name:
            tgt_key_to_name[nk] = pb.name
        tgt_rest_q[pb.name] = (tgt_arm_w @ pb.bone.matrix_local).to_3x3().to_quaternion().normalized()

    id_q = Quaternion((1.0, 0.0, 0.0, 0.0))

    # Support `.hymotion.json` in multi-actor mode too!
    if fp.suffix.lower() == ".json":
        doc = json.loads(fp.read_text(encoding="utf-8"))
        frames = doc.get("frames") or []
        if len(frames) < 2:
            warnings.append(f"HY-Motion 文件 `{fp.name}` 帧数不足，已跳过。")
            return None

        q_smpl_to_b = Quaternion((1.0, 0.0, 0.0), math.pi / 2.0).normalized()
        q_smpl_to_b_inv = q_smpl_to_b.inverted()
        src_forward_b = Vector((0.0, -1.0, 0.0))
        q_src_to_scene = _xy_yaw_quat(src_forward_b, scene_forward_ref)
        q_src_to_scene_inv = q_src_to_scene.inverted()

        q_tgt_to_scene = _xy_yaw_quat(tgt_forward, scene_forward_ref)

        j_tpl_vecs = [Vector(p) for p in SMPLH_J_TEMPLATE_BODY]
        rel_offsets_body = [j_tpl_vecs[0]] + [
            j_tpl_vecs[j] - j_tpl_vecs[SMPLH_PARENTS[j]] for j in range(1, 22)
        ]
        matched_idx_to_tgt: Dict[int, str] = {}
        rest_pose_align_q: Dict[str, Quaternion] = {}
        for j_idx, canon_key in SMPLH_IDX_TO_CANONICAL.items():
            tname = tgt_key_to_name.get(canon_key)
            if not tname:
                continue
            matched_idx_to_tgt[j_idx] = tname
            d_src_smpl = None
            if j_idx in _SMPLH_LIMB_CHILD_IDX:
                d_src_smpl = j_tpl_vecs[_SMPLH_LIMB_CHILD_IDX[j_idx]] - j_tpl_vecs[j_idx]
            elif j_idx == 20:
                d_src_smpl = Vector((1.0, 0.0, 0.0))
            elif j_idx == 21:
                d_src_smpl = Vector((-1.0, 0.0, 0.0))
            if d_src_smpl is not None and d_src_smpl.length > 1e-4:
                d_tgt = (tgt_arm_w @ target_arm.data.bones[tname].tail_local) - (
                    tgt_arm_w @ target_arm.data.bones[tname].head_local
                )
                if d_tgt.length > 1e-4:
                    d_src_scene = (q_src_to_scene @ (q_smpl_to_b @ d_src_smpl.normalized())).normalized()
                    d_tgt_scene = (q_tgt_to_scene @ d_tgt.normalized()).normalized()
                    q_cal = d_tgt_scene.rotation_difference(d_src_scene).normalized()
                    if q_cal.angle < math.radians(55.0):
                        rest_pose_align_q[tname] = q_cal

        lh_cal = rest_pose_align_q.get(matched_idx_to_tgt.get(20, ""))
        rh_cal = rest_pose_align_q.get(matched_idx_to_tgt.get(21, ""))
        for j_idx, tname in matched_idx_to_tgt.items():
            if 22 <= j_idx <= 36 and lh_cal is not None:
                rest_pose_align_q[tname] = lh_cal
            elif 37 <= j_idx <= 51 and rh_cal is not None:
                rest_pose_align_q[tname] = rh_cal

        src_fps = max(1.0, float(doc.get("fps", 30.0)))
        scene_fps = max(1.0, float(context.scene.render.fps))
        out_len = max(2, int(round(len(frames) * (scene_fps / src_fps))))

        def _dec(fr):
            th_v = Vector(fr.get("Th") or [0, 0, 0])
            rh_raw = fr.get("Rh") or [0, 0, 0]
            poses_raw = fr.get("poses") or []
            poff = -3 if len(poses_raw) == 69 else 0
            qs = [id_q.copy() for _ in range(52)]
            qs[0] = _axis_angle_to_quat(rh_raw)
            for j in range(1, 52):
                si = poff + 3 * j
                if 0 <= si and si + 2 < len(poses_raw):
                    qs[j] = _axis_angle_to_quat((poses_raw[si], poses_raw[si + 1], poses_raw[si + 2]))
            return th_v, qs

        decoded = [_dec(f) for f in frames]
        support_ys = []
        for th_v, ql in decoded:
            qw = [ql[0]]
            pos = [th_v + rel_offsets_body[0]]
            for j in range(1, 22):
                pa = SMPLH_PARENTS[j]
                qw.append((qw[pa] @ ql[j]).normalized())
                pos.append(pos[pa] + (qw[pa] @ rel_offsets_body[j]))
            support_ys.append(min(pos[4].y, pos[5].y, pos[7].y, pos[8].y, pos[10].y, pos[11].y, pos[20].y, pos[21].y))
        support_ys.sort()
        src_floor_y = min(support_ys[min(len(support_ys) - 1, int(len(support_ys) * 0.05))], 0.05)
        src_hips_height = max(0.15, float(SMPLH_J_TEMPLATE_BODY[0][1] - SMPLH_J_TEMPLATE_BODY[10][1]))
        z_scale = tgt_hips_height / src_hips_height

        q_arm_l = Quaternion(scene_forward_ref, math.radians(slot.arm_spread_deg)).normalized() if abs(slot.arm_spread_deg) > 1e-3 else id_q
        q_arm_r = Quaternion(-scene_forward_ref, math.radians(slot.arm_spread_deg)).normalized() if abs(slot.arm_spread_deg) > 1e-3 else id_q

        raw_xy: List[Tuple[float, float]] = []
        hips_z: List[float] = []
        hips_rot: List[Quaternion] = []
        matched_children = [(j_idx, tname) for j_idx, tname in matched_idx_to_tgt.items() if tname != tgt_hips_name]
        child_quats: Dict[str, List[Quaternion]] = {tname: [] for _, tname in matched_children}

        max_d = len(decoded) - 1
        for i in range(out_len):
            sf = (i / float(max(1, out_len - 1))) * max_d
            f0 = int(math.floor(sf))
            f1 = min(max_d, f0 + 1)
            al = max(0.0, min(1.0, sf - f0))
            th0, ql0 = decoded[f0]
            if f1 == f0 or al < 1e-5:
                th_now, ql_now = th0, ql0
            else:
                th1, ql1 = decoded[f1]
                th_now = th0.lerp(th1, al)
                ql_now = [_slerp_compat(ql0[j], ql1[j], al) for j in range(52)]

            q_sw = [ql_now[0]]
            for j in range(1, 52):
                q_sw.append((q_sw[SMPLH_PARENTS[j]] @ ql_now[j]).normalized())

            p_pel_smpl = th_now + rel_offsets_body[0]
            p_pel_scene = q_src_to_scene @ (q_smpl_to_b @ p_pel_smpl)
            raw_xy.append((float(p_pel_scene.x), float(p_pel_scene.y)))
            hips_z.append((float(p_pel_smpl.y) - src_floor_y) * z_scale + tgt_floor_z)

            q_goal: Dict[str, Quaternion] = {}
            for j_idx, tname in matched_idx_to_tgt.items():
                qd = (q_src_to_scene @ (q_smpl_to_b @ q_sw[j_idx] @ q_smpl_to_b_inv) @ q_src_to_scene_inv).normalized()
                if tname in rest_pose_align_q:
                    qd = (qd @ rest_pose_align_q[tname]).normalized()
                q_goal[tname] = (qd @ q_tgt_to_scene).normalized()

            if abs(slot.arm_spread_deg) > 1e-3:
                qh = q_goal[tgt_hips_name]
                q_h_scene = (qh @ q_tgt_to_scene.inverted()).normalized()
                q_sp_l = (q_h_scene @ q_arm_l @ q_h_scene.inverted()).normalized()
                q_sp_r = (q_h_scene @ q_arm_r @ q_h_scene.inverted()).normalized()
                for j_idx, tname in matched_idx_to_tgt.items():
                    if j_idx in {16, 18, 20} or (22 <= j_idx <= 36):
                        q_goal[tname] = (q_sp_l @ q_goal[tname]).normalized()
                    elif j_idx in {17, 19, 21} or (37 <= j_idx <= 51):
                        q_goal[tname] = (q_sp_r @ q_goal[tname]).normalized()

            hips_rot.append(q_goal[tgt_hips_name])
            for _j_idx, tname in matched_children:
                tpb = target_arm.pose.bones[tname]
                parent_q = id_q
                anc = tpb.parent
                while anc is not None:
                    if anc.name in q_goal:
                        parent_q = q_goal[anc.name]
                        break
                    anc = anc.parent
                q_jw = (parent_q.inverted() @ q_goal[tname]).normalized()
                rt = tgt_rest_q[tname]
                child_quats[tname].append((rt.inverted() @ q_jw @ rt).normalized())

        return {
            "target_arm": target_arm,
            "tgt_hips_name": tgt_hips_name,
            "tgt_floor_z": tgt_floor_z,
            "src_f_start": 0,
            "frame_count": out_len,
            "natural_scale": z_scale,
            "raw_xy": raw_xy,
            "hips_z": hips_z,
            "hips_rot": hips_rot,
            "child_quats": child_quats,
        }

    # Standard FBX / BVH path (FlowHMR aligned scene export!)
    scene = context.scene
    orig_frame = scene.frame_current
    arms, new_objs, new_acts = _import_all_clip_armatures_isolated(context, str(fp))
    try:
        if not arms:
            warnings.append(f"文件 `{fp.name}` 中未找到有效骨架。")
            return None
        arm_idx = max(0, min(len(arms) - 1, int(slot.source_armature_index)))
        src_arm = arms[arm_idx]
        if not src_arm.animation_data or not src_arm.animation_data.action:
            warnings.append(f"文件 `{fp.name}` 中骨架 `{src_arm.name}` 没有动画数据。")
            return None

        src_is_smplh = _is_smplh_armature(src_arm)
        act = src_arm.animation_data.action
        f_min = int(math.floor(act.frame_range[0]))
        f_max = int(math.ceil(act.frame_range[1]))
        if f_min < 0 and f_max >= 1:
            f_min = 0
        out_len = max(2, f_max - f_min + 1)

        src_hips_name = _find_hips_bone_name(src_arm)
        if not src_hips_name:
            warnings.append(f"文件 `{fp.name}` 未找到根骨骼。")
            return None

        src_hips_z, src_floor_z, src_forward = _measure_armature_rest_geometry(src_arm, src_hips_name)
        src_hips_height = max(0.15, src_hips_z - src_floor_z)
        z_scale = tgt_hips_height / src_hips_height

        q_src_to_scene = _xy_yaw_quat(src_forward, scene_forward_ref)
        q_src_to_scene_inv = q_src_to_scene.inverted()

        q_tgt_to_scene = _xy_yaw_quat(tgt_forward, scene_forward_ref)

        src_arm_w = src_arm.matrix_world
        matched_pairs: List[Tuple[str, str]] = []
        src_rest_q: Dict[str, Quaternion] = {}
        rest_pose_align_q: Dict[str, Quaternion] = {}
        cal_keys = {
            "leftarm", "rightarm", "leftforearm", "rightforearm",
            "lefthand", "righthand",
            "leftupleg", "rightupleg", "leftleg", "rightleg",
        }
        for spb in src_arm.pose.bones:
            if not src_is_smplh and spb.name in target_arm.pose.bones:
                tname = spb.name
            else:
                tname = tgt_key_to_name.get(_normalize_bone_key(spb.name, is_smplh=src_is_smplh))
            if tname:
                matched_pairs.append((spb.name, tname))
                src_rest_q[spb.name] = (src_arm_w @ spb.bone.matrix_local).to_3x3().to_quaternion().normalized()
                nk = _normalize_bone_key(tname, is_smplh=tgt_is_smplh)
                if nk in cal_keys:
                    d_src = (src_arm_w @ spb.bone.tail_local) - (src_arm_w @ spb.bone.head_local)
                    d_tgt = (tgt_arm_w @ target_arm.data.bones[tname].tail_local) - (
                        tgt_arm_w @ target_arm.data.bones[tname].head_local
                    )
                    if d_src.length > 1e-4 and d_tgt.length > 1e-4:
                        d_src_scene = (q_src_to_scene @ d_src.normalized()).normalized()
                        d_tgt_scene = (q_tgt_to_scene @ d_tgt.normalized()).normalized()
                        q_cal = d_tgt_scene.rotation_difference(d_src_scene).normalized()
                        if q_cal.angle < math.radians(55.0):
                            rest_pose_align_q[tname] = q_cal

        if not matched_pairs:
            warnings.append(f"文件 `{fp.name}` 与目标骨架 `{target_arm.name}` 未匹配到任何骨骼。")
            return None

        q_arm_l = Quaternion(scene_forward_ref, math.radians(slot.arm_spread_deg)).normalized() if abs(slot.arm_spread_deg) > 1e-3 else id_q
        q_arm_r = Quaternion(-scene_forward_ref, math.radians(slot.arm_spread_deg)).normalized() if abs(slot.arm_spread_deg) > 1e-3 else id_q

        raw_xy: List[Tuple[float, float]] = []
        hips_z: List[float] = []
        hips_rot: List[Quaternion] = []
        child_quats: Dict[str, List[Quaternion]] = {t: [] for _, t in matched_pairs if t != tgt_hips_name}

        for i in range(out_len):
            scene.frame_set(f_min + i)
            context.view_layer.update()

            q_goal: Dict[str, Quaternion] = {}
            for sname, tname in matched_pairs:
                spb = src_arm.pose.bones[sname]
                r_pose_w = (src_arm_w @ spb.matrix).to_3x3().to_quaternion().normalized()
                qd = (r_pose_w @ src_rest_q[sname].inverted()).normalized()
                if q_src_to_scene.angle > 1e-4:
                    qd = (q_src_to_scene @ qd @ q_src_to_scene_inv).normalized()
                if tname in rest_pose_align_q:
                    qd = (qd @ rest_pose_align_q[tname]).normalized()
                q_goal[tname] = (qd @ q_tgt_to_scene).normalized()

            if abs(slot.arm_spread_deg) > 1e-3:
                qh = q_goal.get(tgt_hips_name, id_q)
                q_h_scene = (qh @ q_tgt_to_scene.inverted()).normalized()
                q_sp_l = (q_h_scene @ q_arm_l @ q_h_scene.inverted()).normalized()
                q_sp_r = (q_h_scene @ q_arm_r @ q_h_scene.inverted()).normalized()
                for _sname, tname in matched_pairs:
                    nk = _normalize_bone_key(tname, is_smplh=tgt_is_smplh)
                    if nk in {"leftarm", "leftforearm", "lefthand"} or nk.startswith("lefthand"):
                        q_goal[tname] = (q_sp_l @ q_goal[tname]).normalized()
                    elif nk in {"rightarm", "rightforearm", "righthand"} or nk.startswith("righthand"):
                        q_goal[tname] = (q_sp_r @ q_goal[tname]).normalized()

            p_src_w = src_arm_w @ src_arm.pose.bones[src_hips_name].head
            p_scene = q_src_to_scene @ Vector((float(p_src_w.x), float(p_src_w.y), 0.0))
            raw_xy.append((float(p_scene.x), float(p_scene.y)))
            hips_z.append((float(p_src_w.z) - src_floor_z) * z_scale + tgt_floor_z)
            hips_rot.append(q_goal[tgt_hips_name])

            for _sname, tname in matched_pairs:
                if tname == tgt_hips_name:
                    continue
                tpb = target_arm.pose.bones[tname]
                parent_q = id_q
                anc = tpb.parent
                while anc is not None:
                    if anc.name in q_goal:
                        parent_q = q_goal[anc.name]
                        break
                    anc = anc.parent
                q_jw = (parent_q.inverted() @ q_goal[tname]).normalized()
                rt = tgt_rest_q[tname]
                child_quats[tname].append((rt.inverted() @ q_jw @ rt).normalized())

        return {
            "target_arm": target_arm,
            "tgt_hips_name": tgt_hips_name,
            "tgt_floor_z": tgt_floor_z,
            "src_f_start": f_min,
            "frame_count": out_len,
            "natural_scale": z_scale,
            "raw_xy": raw_xy,
            "hips_z": hips_z,
            "hips_rot": hips_rot,
            "child_quats": child_quats,
        }
    finally:
        _cleanup_imported_data(new_objs, new_acts)
        try:
            scene.frame_set(orig_frame)
            context.view_layer.update()
        except Exception:
            pass


def retarget_multi_actor_scene(
    context,
    slots: List[MultiActorSlotSpec],
    start_frame: int = 1,
    spacing_offset_m: float = 0.0,
    shared_scale_mode: str = "AVERAGE",
    clear_existing: bool = True,
    preserve_frame_offset: bool = True,
) -> MultiActorReport:
    """Retarget a multi-person aligned scene (e.g. two characters hugging/dancing/fighting) onto
    multiple target Armatures simultaneously while preserving their exact shared 3D relative positions,
    facing orientations, and synchronized frame timing!

    `spacing_offset_m`:
        - `0.0` = exact calibrated distance from FlowHMR aligned scene.
        - `> 0` (e.g. `+0.12` m) = gently separates actors along the centroid line for bulky armored
          characters (like Thanos) to prevent chestplate clipping while keeping the hug synchronized.
        - `< 0` = pulls actors slightly closer together.
    """
    from mathutils import Quaternion, Vector

    report = MultiActorReport(frame_start=int(start_frame))
    valid_slots = [s for s in slots if s.target_arm is not None and s.target_arm.type == "ARMATURE" and s.filepath]
    if not valid_slots:
        raise RuntimeError("请先为至少一个多人槽位指定有效的人物骨架和动作文件！")

    # Establish shared scene forward direction from Actor 0
    arm0 = valid_slots[0].target_arm
    hips0 = _find_hips_bone_name(arm0)
    if not hips0:
        raise RuntimeError(f"角色 `{arm0.name}` 未找到根骨骼。")
    _, _, scene_forward_ref = _measure_armature_rest_geometry(arm0, hips0)

    # 1. Sample every actor's full un-zeroed trajectory & rotations
    sampled_actors: List[Dict[str, Any]] = []
    for sl in valid_slots:
        data = _sample_actor_world_trajectory(context, sl, scene_forward_ref, report.warnings)
        if data is not None:
            sampled_actors.append(data)

    if not sampled_actors:
        raise RuntimeError("未能从多人槽位中读取到任何有效动作数据。")

    # 2. Compute shared scene horizontal origin, anchor, scale, and frame timeline!
    if shared_scale_mode == "ACTOR_0":
        shared_xy_scale = float(sampled_actors[0]["natural_scale"])
    else:
        shared_xy_scale = sum(float(a["natural_scale"]) for a in sampled_actors) / float(len(sampled_actors))

    # Source centroid at initial frame of all actors
    src_origin_x = sum(a["raw_xy"][0][0] for a in sampled_actors) / float(len(sampled_actors))
    src_origin_y = sum(a["raw_xy"][0][1] for a in sampled_actors) / float(len(sampled_actors))

    # Target scene anchor = midpoint of all target Armatures' rest hips XY so characters stay right in user's scene!
    tgt_anchor_xs = []
    tgt_anchor_ys = []
    for a in sampled_actors:
        ta = a["target_arm"]
        hp = ta.pose.bones[a["tgt_hips_name"]]
        hw = ta.matrix_world @ hp.bone.head_local
        tgt_anchor_xs.append(float(hw.x))
        tgt_anchor_ys.append(float(hw.y))
    anchor_x = sum(tgt_anchor_xs) / float(len(tgt_anchor_xs))
    anchor_y = sum(tgt_anchor_ys) / float(len(tgt_anchor_ys))

    min_src_f = min(a["src_f_start"] for a in sampled_actors) if preserve_frame_offset else 0

    # Precompute scaled world XY per actor & frame index
    actor_world_xy: List[Dict[int, Vector]] = []
    max_rel_frame = 0
    for a in sampled_actors:
        f_off = (a["src_f_start"] - min_src_f) if preserve_frame_offset else 0
        a["frame_offset"] = f_off
        xy_map: Dict[int, Vector] = {}
        for i, (rx, ry) in enumerate(a["raw_xy"]):
            rel_f = f_off + i
            max_rel_frame = max(max_rel_frame, rel_f)
            wx = anchor_x + (rx - src_origin_x) * shared_xy_scale
            wy = anchor_y + (ry - src_origin_y) * shared_xy_scale
            xy_map[rel_f] = Vector((wx, wy, 0.0))
        actor_world_xy.append(xy_map)

    # 3. Apply optional interactive spacing offset along live horizontal centroid line & measure min separation
    min_pair_dist = float("inf")
    if len(sampled_actors) >= 2:
        for rel_f in range(max_rel_frame + 1):
            active_idxs = [k for k in range(len(sampled_actors)) if rel_f in actor_world_xy[k]]
            if len(active_idxs) < 2:
                continue
            cx = sum(actor_world_xy[k][rel_f].x for k in active_idxs) / float(len(active_idxs))
            cy = sum(actor_world_xy[k][rel_f].y for k in active_idxs) / float(len(active_idxs))
            centroid = Vector((cx, cy, 0.0))

            if abs(spacing_offset_m) > 1e-5:
                half_shift = float(spacing_offset_m) * 0.5
                for k in active_idxs:
                    d_out = actor_world_xy[k][rel_f] - centroid
                    if d_out.length > 1e-4:
                        actor_world_xy[k][rel_f] = actor_world_xy[k][rel_f] + d_out.normalized() * half_shift

            for idx_i in range(len(active_idxs)):
                for idx_j in range(idx_i + 1, len(active_idxs)):
                    pa = actor_world_xy[active_idxs[idx_i]][rel_f]
                    pb = actor_world_xy[active_idxs[idx_j]][rel_f]
                    d = (pa - pb).length
                    if d < min_pair_dist:
                        min_pair_dist = d

    # 4. Bake synchronized keyframes onto EVERY target Armature!
    frame_end = int(start_frame) + max_rel_frame
    for k, a in enumerate(sampled_actors):
        ta = a["target_arm"]
        hips_name = a["tgt_hips_name"]
        hips_pb = ta.pose.bones[hips_name]
        ta_w = ta.matrix_world
        hips_rest_head_w = ta_w @ hips_pb.bone.head_local
        hips_space_3x3 = (ta_w @ hips_pb.bone.matrix_local).to_3x3()
        hips_space_inv = hips_space_3x3.inverted()
        hips_rest_q = hips_space_3x3.to_quaternion().normalized()

        f_off = a["frame_offset"]
        a_start = int(start_frame) + f_off
        a_end = a_start + a["frame_count"] - 1
        if clear_existing:
            remove_keyframes_in_range(ta, a_start, a_end)

        prev_h_q: Optional[Quaternion] = None
        prev_c_q: Dict[str, Quaternion] = {}
        child_bones = list(a["child_quats"].keys())

        for i in range(a["frame_count"]):
            rel_f = f_off + i
            frame = float(int(start_frame) + rel_f)
            xy_vec = actor_world_xy[k][rel_f]
            world_pos = Vector((xy_vec.x, xy_vec.y, a["hips_z"][i]))

            hips_pb.location = hips_space_inv @ (world_pos - hips_rest_head_w)
            hips_pb.keyframe_insert(data_path="location", frame=frame)

            h_local_q = (hips_rest_q.inverted() @ a["hips_rot"][i] @ hips_rest_q).normalized()
            if prev_h_q is not None:
                h_local_q.make_compatible(prev_h_q)
            prev_h_q = h_local_q.copy()
            if hips_pb.rotation_mode == "QUATERNION":
                hips_pb.rotation_quaternion = h_local_q
                hips_pb.keyframe_insert(data_path="rotation_quaternion", frame=frame)
            else:
                hips_pb.rotation_euler = h_local_q.to_euler(hips_pb.rotation_mode)
                hips_pb.keyframe_insert(data_path="rotation_euler", frame=frame)

            for bn in child_bones:
                pb = ta.pose.bones.get(bn)
                if pb is None:
                    continue
                q = a["child_quats"][bn][i].copy().normalized()
                if bn in prev_c_q:
                    q.make_compatible(prev_c_q[bn])
                prev_c_q[bn] = q.copy()
                if pb.rotation_mode == "QUATERNION":
                    pb.rotation_quaternion = q
                    pb.keyframe_insert(data_path="rotation_quaternion", frame=frame)
                else:
                    pb.rotation_euler = q.to_euler(pb.rotation_mode)
                    pb.keyframe_insert(data_path="rotation_euler", frame=frame)

        for fc in get_fcurves_for_id(ta):
            try:
                fc.update()
            except Exception:
                pass

    context.scene.frame_start = min(context.scene.frame_start, int(start_frame))
    context.scene.frame_end = max(context.scene.frame_end, frame_end)
    context.scene.frame_set(int(start_frame))
    context.view_layer.update()
    tag_animation_areas_redraw(context)

    report.actors_retargeted = len(sampled_actors)
    report.total_frames = max_rel_frame + 1
    report.frame_end = frame_end
    report.min_actor_distance_m = round(min_pair_dist, 3) if min_pair_dist < 1e6 else 0.0
    return report

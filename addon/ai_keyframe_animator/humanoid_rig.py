"""Biomechanical Humanoid Rig Detector & Anatomical Pose Solver (v1.2).

Key capabilities:
1. Automatic T-pose / A-pose -> Natural Relaxed Neutral conversion (zero scarecrow T-pose)
2. Zero-sign-error anatomical parameters (same positive angles for left & right limbs)
3. Full 360-degree acrobatic hips_yaw / hips_pitch / hips_roll support with automatic
   quaternion step subdivision (flips, cartwheels, breakdance Thomas flares, handstands)
4. Per-bone geometric finger curl axes (`d_finger x palm_in`) so fingers & thumbs curl
   cleanly into the palm without twisting or mesh crushing
5. Multi-mode floor contact grounding (`ground_contact`: "feet" | "hands" | "auto" | "none")
   with dense anti-jitter in-between sampling for silky-smooth grounded motion
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .compat import remove_keyframes_in_range


_CORE_SLOT_PATTERNS: Dict[str, List[str]] = {
    "hips": [r"(?:^|[:._\-\s])hips$", r"(?:^|[:._\-\s])pelvis$", r"(?:^|[:._\-\s])root_hips$"],
    "spine": [r"(?:^|[:._\-\s])spine$", r"(?:^|[:._\-\s])spine_?0?0$", r"(?:^|[:._\-\s])spine_?01$"],
    "spine1": [r"(?:^|[:._\-\s])spine_?0?1$", r"(?:^|[:._\-\s])chest$", r"(?:^|[:._\-\s])spine_?02$"],
    "spine2": [r"(?:^|[:._\-\s])spine_?0?2$", r"(?:^|[:._\-\s])upper_?chest$", r"(?:^|[:._\-\s])spine_?03$"],
    "neck": [r"(?:^|[:._\-\s])neck(?:_?0?1)?$"],
    "head": [r"(?:^|[:._\-\s])head$"],
    "left_shoulder": [r"left_?shoulder$", r"shoulder[._]l$", r"clavicle[._]l$", r"l_clavicle$"],
    "left_arm": [r"left_?arm$", r"left_?upper_?arm$", r"upper_?arm[._]l$", r"arm[._]l$", r"l_upperarm$"],
    "left_forearm": [r"left_?fore_?arm$", r"left_?lower_?arm$", r"fore_?arm[._]l$", r"lower_?arm[._]l$", r"l_forearm$"],
    "left_hand": [r"left_?hand$", r"hand[._]l$", r"l_hand$"],
    "right_shoulder": [r"right_?shoulder$", r"shoulder[._]r$", r"clavicle[._]r$", r"r_clavicle$"],
    "right_arm": [r"right_?arm$", r"right_?upper_?arm$", r"upper_?arm[._]r$", r"arm[._]r$", r"r_upperarm$"],
    "right_forearm": [r"right_?fore_?arm$", r"right_?lower_?arm$", r"fore_?arm[._]r$", r"lower_?arm[._]r$", r"r_forearm$"],
    "right_hand": [r"right_?hand$", r"hand[._]r$", r"r_hand$"],
    "left_upleg": [r"left_?up_?leg$", r"left_?thigh$", r"thigh[._]l$", r"upleg[._]l$", r"l_thigh$"],
    "left_leg": [r"left_?leg$", r"left_?calf$", r"left_?shin$", r"shin[._]l$", r"calf[._]l$", r"leg[._]l$", r"l_calf$"],
    "left_foot": [r"left_?foot$", r"foot[._]l$", r"l_foot$"],
    "left_toe": [r"left_?toe_?base$", r"left_?toe$", r"toe[._]l$"],
    "right_upleg": [r"right_?up_?leg$", r"right_?thigh$", r"thigh[._]r$", r"upleg[._]r$", r"r_thigh$"],
    "right_leg": [r"right_?leg$", r"right_?calf$", r"right_?shin$", r"shin[._]r$", r"calf[._]r$", r"leg[._]r$", r"r_calf$"],
    "right_foot": [r"right_?foot$", r"foot[._]r$", r"r_foot$"],
    "right_toe": [r"right_?toe_?base$", r"right_?toe$", r"toe[._]r$"],
}

_REQUIRED_HUMANOID_SLOTS = {
    "hips",
    "head",
    "left_arm",
    "left_forearm",
    "right_arm",
    "right_forearm",
    "left_upleg",
    "left_leg",
    "right_upleg",
    "right_leg",
}

_FINGER_GROUPS = ("thumb", "index", "middle", "ring", "pinky")

# Moderate anatomical curl degrees per finger segment [seg1, seg2, seg3].
# Calibrated so already semi-curved Mixamo/Tripo rest hands never fold into the palm mesh!
HAND_GESTURE_CURLS: Dict[str, Dict[str, Tuple[float, float, float]]] = {
    "relaxed": {
        "thumb": (6.0, 6.0, 4.0),
        "index": (6.0, 8.0, 6.0),
        "middle": (8.0, 10.0, 8.0),
        "ring": (10.0, 12.0, 8.0),
        "pinky": (12.0, 14.0, 10.0),
    },
    "fist": {
        "thumb": (24.0, 26.0, 16.0),
        "index": (46.0, 52.0, 38.0),
        "middle": (50.0, 56.0, 42.0),
        "ring": (52.0, 58.0, 42.0),
        "pinky": (54.0, 60.0, 42.0),
    },
    "open": {
        "thumb": (-8.0, -6.0, -4.0),
        "index": (-10.0, -8.0, -4.0),
        "middle": (-10.0, -8.0, -4.0),
        "ring": (-8.0, -6.0, -4.0),
        "pinky": (-8.0, -6.0, -4.0),
    },
    "point": {
        "thumb": (22.0, 22.0, 14.0),
        "index": (-8.0, -6.0, -4.0),
        "middle": (50.0, 56.0, 40.0),
        "ring": (52.0, 58.0, 42.0),
        "pinky": (54.0, 60.0, 42.0),
    },
    "snap_ready": {
        "thumb": (26.0, 20.0, 10.0),
        "index": (-4.0, 4.0, 4.0),
        "middle": (38.0, 34.0, 20.0),
        "ring": (50.0, 54.0, 38.0),
        "pinky": (52.0, 56.0, 40.0),
    },
    "snap_done": {
        "thumb": (-10.0, -6.0, -2.0),
        "index": (-8.0, -4.0, 0.0),
        "middle": (56.0, 62.0, 44.0),
        "ring": (52.0, 56.0, 40.0),
        "pinky": (54.0, 58.0, 40.0),
    },
}

VALID_HAND_POSES = set(HAND_GESTURE_CURLS.keys())
VALID_GROUND_CONTACTS = {"feet", "hands", "auto", "none"}


@dataclass
class HumanoidRigInfo:
    armature_name: str
    bones: Dict[str, str]
    fingers: Dict[str, Dict[str, List[str]]]
    forward: Any
    up: Any
    left: Any
    right: Any
    rest_pose_type: str
    height: float
    rest_floor_z: float
    q_rest_to_neutral_l: Any
    q_rest_to_neutral_r: Any
    elbow_axis_rest_l: Any
    elbow_axis_rest_r: Any
    palm_in_rest_l: Any  # Unit vector in REST world space pointing INTO Left palm
    palm_in_rest_r: Any  # Unit vector in REST world space pointing INTO Right palm
    wrist_flex_axis_rest_l: Any
    wrist_flex_axis_rest_r: Any
    bone_snapshots: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def to_context_dict(self) -> Dict[str, Any]:
        return {
            "detected": True,
            "rest_pose_type": self.rest_pose_type,
            "height_meters": round(self.height, 3),
            "rest_floor_z": round(self.rest_floor_z, 4),
            "has_left_fingers": any(self.fingers["left"].values()),
            "has_right_fingers": any(self.fingers["right"].values()),
            "mapped_slots": sorted(self.bones.keys()),
        }


def _match_slot_bone(bone_names: List[str], patterns: List[str], used: Set[str]) -> Optional[str]:
    for pat in patterns:
        rx = re.compile(pat, re.IGNORECASE)
        for name in bone_names:
            if name in used:
                continue
            if rx.search(name):
                return name
    return None


def _detect_finger_chains(armature_obj, hand_bone_name: Optional[str], side: str) -> Dict[str, List[str]]:
    """Find ordered finger bone chains [seg1, seg2, seg3] for thumb/index/middle/ring/pinky."""
    chains: Dict[str, List[str]] = {fg: [] for fg in _FINGER_GROUPS}
    if not hand_bone_name or not armature_obj.pose:
        return chains

    side_tokens = ("left", "_l", ".l", "l_") if side == "left" else ("right", "_r", ".r", "r_")
    all_names = [pb.name for pb in armature_obj.pose.bones]

    for fg in _FINGER_GROUPS:
        matched = []
        for name in all_names:
            lname = name.lower()
            if fg not in lname:
                continue
            if not any(tok in lname for tok in side_tokens):
                continue
            if lname.endswith(("_end", "end", "4")):
                continue
            matched.append(name)

        def _depth(bname: str) -> int:
            pb = armature_obj.pose.bones.get(bname)
            d = 0
            while pb and pb.parent:
                d += 1
                pb = pb.parent
            return d

        matched.sort(key=lambda n: (_depth(n), n))
        chains[fg] = matched[:3]
    return chains


def detect_humanoid_rig(armature_obj) -> Optional[HumanoidRigInfo]:
    """Inspect an Armature and return `HumanoidRigInfo` if it is a recognizable humanoid biped."""
    if not armature_obj or armature_obj.type != "ARMATURE" or not armature_obj.pose:
        return None

    from mathutils import Vector

    bone_names = [pb.name for pb in armature_obj.pose.bones]
    mapped: Dict[str, str] = {}
    used: Set[str] = set()

    for slot, patterns in _CORE_SLOT_PATTERNS.items():
        found = _match_slot_bone(bone_names, patterns, used)
        if found:
            mapped[slot] = found
            used.add(found)

    if not _REQUIRED_HUMANOID_SLOTS.issubset(mapped.keys()):
        return None

    arm_w = armature_obj.matrix_world

    def _rest_head_w(slot: str) -> Vector:
        b = armature_obj.data.bones[mapped[slot]]
        return arm_w @ b.head_local

    def _rest_tail_w(slot: str) -> Vector:
        b = armature_obj.data.bones[mapped[slot]]
        return arm_w @ b.tail_local

    up = Vector((0.0, 0.0, 1.0))
    la_pos = _rest_tail_w("left_arm")
    ra_pos = _rest_tail_w("right_arm")
    left_raw = la_pos - ra_pos
    left_raw.z = 0.0
    if left_raw.length < 1e-4:
        return None
    left = left_raw.normalized()
    right = -left
    forward = left.cross(up).normalized()

    for foot_slot, toe_slot in (("left_foot", "left_toe"), ("right_foot", "right_toe")):
        if foot_slot in mapped:
            f_dir = (
                _rest_tail_w(toe_slot) - _rest_head_w(foot_slot)
                if toe_slot in mapped
                else (_rest_tail_w(foot_slot) - _rest_head_w(foot_slot))
            )
            f_dir.z = 0.0
            if f_dir.length > 1e-3:
                if f_dir.dot(forward) < 0.0:
                    forward = -forward
                    left = up.cross(forward).normalized()
                    right = -left
                break

    all_z = []
    for slot in mapped:
        all_z.append(_rest_head_w(slot).z)
        all_z.append(_rest_tail_w(slot).z)
    foot_z_candidates = []
    for fslot in ("left_foot", "right_foot", "left_toe", "right_toe"):
        if fslot in mapped:
            foot_z_candidates.append(_rest_head_w(fslot).z)
            foot_z_candidates.append(_rest_tail_w(fslot).z)
    rest_floor_z = min(foot_z_candidates) if foot_z_candidates else min(all_z)
    head_top_z = max(_rest_tail_w("head").z, max(all_z))
    height = max(0.2, head_top_z - rest_floor_z)

    la_dir = (_rest_tail_w("left_arm") - _rest_head_w("left_arm")).normalized()
    ra_dir = (_rest_tail_w("right_arm") - _rest_head_w("right_arm")).normalized()
    down = -up

    avg_angle_from_down_deg = 0.5 * (
        math.degrees(la_dir.angle(down)) + math.degrees(ra_dir.angle(down))
    )
    if avg_angle_from_down_deg >= 62.0:
        rest_pose_type = "T_POSE"
    elif avg_angle_from_down_deg >= 25.0:
        rest_pose_type = "A_POSE"
    else:
        rest_pose_type = "RELAXED"

    neutral_dir_l = (down + 0.17 * left).normalized()
    neutral_dir_r = (down + 0.17 * right).normalized()

    q_rest_to_neutral_l = la_dir.rotation_difference(neutral_dir_l).normalized()
    q_rest_to_neutral_r = ra_dir.rotation_difference(neutral_dir_r).normalized()

    elbow_axis_rest_l = (q_rest_to_neutral_l.inverted() @ right).normalized()
    elbow_axis_rest_r = (q_rest_to_neutral_r.inverted() @ right).normalized()

    # In natural hanging neutral pose, Left palm faces Right (+R) and Right palm faces Left (+L).
    # Transform palm-inward normal back into REST world space!
    palm_in_rest_l = (q_rest_to_neutral_l.inverted() @ right).normalized()
    palm_in_rest_r = (q_rest_to_neutral_r.inverted() @ left).normalized()

    wrist_flex_axis_rest_l = (q_rest_to_neutral_l.inverted() @ (-forward)).normalized()
    wrist_flex_axis_rest_r = (q_rest_to_neutral_r.inverted() @ forward).normalized()

    fingers = {
        "left": _detect_finger_chains(armature_obj, mapped.get("left_hand"), "left"),
        "right": _detect_finger_chains(armature_obj, mapped.get("right_hand"), "right"),
    }

    all_rig_bones: Set[str] = set(mapped.values())
    for side in ("left", "right"):
        for ch in fingers[side].values():
            all_rig_bones.update(ch)

    snapshots: Dict[str, Dict[str, Any]] = {}
    for bname in all_rig_bones:
        pb = armature_obj.pose.bones.get(bname)
        if pb is None:
            continue
        space_world_3x3 = (arm_w @ pb.bone.matrix_local).to_3x3()
        space_world_rot_3x3 = space_world_3x3.to_quaternion().to_matrix()
        rest_dir = (arm_w @ pb.bone.tail_local) - (arm_w @ pb.bone.head_local)
        rest_dir_norm = rest_dir.normalized() if rest_dir.length > 1e-6 else Vector((0.0, 0.0, 1.0))
        snapshots[bname] = {
            "space_world_3x3": space_world_3x3,
            "space_world_rot_3x3": space_world_rot_3x3,
            "rest_dir_world": rest_dir_norm,
        }

    return HumanoidRigInfo(
        armature_name=armature_obj.name,
        bones=mapped,
        fingers=fingers,
        forward=forward,
        up=up,
        left=left,
        right=right,
        rest_pose_type=rest_pose_type,
        height=height,
        rest_floor_z=rest_floor_z,
        q_rest_to_neutral_l=q_rest_to_neutral_l,
        q_rest_to_neutral_r=q_rest_to_neutral_r,
        elbow_axis_rest_l=elbow_axis_rest_l,
        elbow_axis_rest_r=elbow_axis_rest_r,
        palm_in_rest_l=palm_in_rest_l,
        palm_in_rest_r=palm_in_rest_r,
        wrist_flex_axis_rest_l=wrist_flex_axis_rest_l,
        wrist_flex_axis_rest_r=wrist_flex_axis_rest_r,
        bone_snapshots=snapshots,
    )


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _rot_q(axis, deg: float):
    from mathutils import Quaternion

    if abs(deg) < 1e-5:
        return Quaternion((1.0, 0.0, 0.0, 0.0))
    return Quaternion(axis, math.radians(deg)).normalized()


def _world_rot_to_bone_local_q(r_world_q, space_world_rot_3x3):
    """Convert a world-space delta quaternion into the PoseBone's exact local basis quaternion."""
    r_space_q = space_world_rot_3x3.to_quaternion().normalized()
    return (r_space_q.inverted() @ r_world_q @ r_space_q).normalized()


def _assign_bone_rotation(pbone, local_q, prev_quats: Dict[str, Any], frame: float) -> str:
    """Assign `local_q` respecting `pbone.rotation_mode` + quaternion continuity, and insert keyframe."""
    mode = pbone.rotation_mode
    prev_q = prev_quats.get(pbone.name)
    q = local_q.copy().normalized()
    if prev_q is not None:
        q.make_compatible(prev_q)
    prev_quats[pbone.name] = q.copy()

    if mode == "QUATERNION":
        pbone.rotation_quaternion = q
        pbone.keyframe_insert(data_path="rotation_quaternion", frame=frame)
        return pbone.path_from_id("rotation_quaternion")
    if mode == "AXIS_ANGLE":
        axis, angle = q.to_axis_angle()
        pbone.rotation_axis_angle = (angle, axis.x, axis.y, axis.z)
        pbone.keyframe_insert(data_path="rotation_axis_angle", frame=frame)
        return pbone.path_from_id("rotation_axis_angle")
    eul = q.to_euler(mode)
    pbone.rotation_euler = eul
    pbone.keyframe_insert(data_path="rotation_euler", frame=frame)
    return pbone.path_from_id("rotation_euler")


def _resolve_ground_contact(kf: Dict[str, Any], hips_offset_z: float, rig_height: float) -> str:
    """Determine floor contact mode for a keyframe: 'feet' | 'hands' | 'auto' | 'none'."""
    gc = str(kf.get("ground_contact", "")).strip().lower()
    if gc in VALID_GROUND_CONTACTS:
        return gc
    # Backward compatibility with `grounded: true/false`
    if "grounded" in kf and kf["grounded"] is not None:
        if not bool(kf["grounded"]):
            return "none"
    if hips_offset_z > rig_height * 0.08:
        return "none"
    # If hips pitch/roll tilts heavily (> 60 deg, e.g. handstand/flare/roll), use "auto" instead of pinning feet!
    hp = abs(float(kf.get("hips_pitch", 0.0))) % 360.0
    hr = abs(float(kf.get("hips_roll", 0.0))) % 360.0
    hp = min(hp, 360.0 - hp)
    hr = min(hr, 360.0 - hr)
    if hp > 55.0 or hr > 55.0:
        return "auto"
    return "feet"


def _compute_world_rotations_for_keyframe(
    rig: HumanoidRigInfo,
    kf: Dict[str, Any],
    enable_hand_gestures: bool = True,
) -> Tuple[Dict[str, Any], Any, str]:
    """Convert one anatomical `humanoid_pose` keyframe into world-space delta quaternions per bone name.

    Returns:
        (bone_name -> world_delta_quaternion, hips_world_offset_vec, ground_contact_mode)
    """
    from mathutils import Quaternion, Vector

    L, R, F, U = rig.left, rig.right, rig.forward, rig.up
    rot_map: Dict[str, Quaternion] = {}

    # 1. Hips (root): UNCLAMPED full-360 support for flips, cartwheels, breakdance flares, handstands!
    hips_yaw = _clamp(kf.get("hips_yaw", 0.0), -1440.0, 1440.0)
    hips_pitch = _clamp(kf.get("hips_pitch", 0.0), -1440.0, 1440.0)
    hips_roll = _clamp(kf.get("hips_roll", 0.0), -1440.0, 1440.0)
    q_hips = (_rot_q(U, hips_yaw) @ _rot_q(L, hips_pitch) @ _rot_q(F, hips_roll)).normalized()
    rot_map[rig.bones["hips"]] = q_hips

    hips_off_raw = kf.get("hips_offset") or [0.0, 0.0, 0.0]
    hips_offset = Vector((float(hips_off_raw[0]), float(hips_off_raw[1]), float(hips_off_raw[2])))
    ground_contact = _resolve_ground_contact(kf, hips_offset.z, rig.height)

    # 2. Spine organic distribution
    spine_lean = _clamp(kf.get("spine_lean", 0.0), -70.0, 105.0)
    spine_twist = _clamp(kf.get("spine_twist", 0.0), -85.0, 85.0)
    spine_tilt = _clamp(kf.get("spine_tilt", 0.0), -60.0, 60.0)

    spine_slots = [s for s in ("spine", "spine1", "spine2") if s in rig.bones]
    if spine_slots:
        weights = {1: (1.0,), 2: (0.45, 0.55), 3: (0.28, 0.36, 0.36)}[len(spine_slots)]
        for s_slot, w in zip(spine_slots, weights):
            q_s = (_rot_q(U, spine_twist * w) @ _rot_q(L, spine_lean * w) @ _rot_q(F, spine_tilt * w)).normalized()
            rot_map[rig.bones[s_slot]] = q_s

    # 3. Neck & Head distribution
    head_nod = _clamp(kf.get("head_nod", 0.0), -60.0, 70.0)
    head_turn = _clamp(kf.get("head_turn", 0.0), -80.0, 80.0)
    head_tilt = _clamp(kf.get("head_tilt", 0.0), -45.0, 45.0)

    if "neck" in rig.bones:
        rot_map[rig.bones["neck"]] = (
            _rot_q(U, head_turn * 0.35) @ _rot_q(L, head_nod * 0.35) @ _rot_q(F, head_tilt * 0.35)
        ).normalized()
        hw = 0.65
    else:
        hw = 1.0
    rot_map[rig.bones["head"]] = (
        _rot_q(U, head_turn * hw) @ _rot_q(L, head_nod * hw) @ _rot_q(F, head_tilt * hw)
    ).normalized()

    # 4. Left & Right Arms (starting from NATURAL HANGING NEUTRAL, NOT T-pose!)
    for side in ("left", "right"):
        arm_cfg = kf.get(f"{side}_arm") or {}
        raise_front = _clamp(arm_cfg.get("raise_front", 5.0), -75.0, 180.0)
        raise_side = _clamp(arm_cfg.get("raise_side", 4.0), -60.0, 178.0)
        arm_twist = _clamp(arm_cfg.get("twist", 0.0), -120.0, 120.0)
        elbow_bend = _clamp(arm_cfg.get("elbow_bend", 16.0), 0.0, 148.0)
        wrist_bend = _clamp(arm_cfg.get("wrist_bend", 0.0), -75.0, 75.0)

        q_neutral = rig.q_rest_to_neutral_l if side == "left" else rig.q_rest_to_neutral_r
        side_axis = F if side == "left" else -F
        twist_axis = U if side == "left" else -U
        elbow_axis = rig.elbow_axis_rest_l if side == "left" else rig.elbow_axis_rest_r

        sh_slot = f"{side}_shoulder"
        sh_elev = _clamp(arm_cfg.get("shoulder_lift", 0.0), -20.0, 35.0)
        auto_elev = max(0.0, (max(raise_front, raise_side) - 65.0) * 0.22)
        total_sh_elev = _clamp(sh_elev + auto_elev, -18.0, 32.0)
        if sh_slot in rig.bones:
            sh_axis = -F if side == "left" else F
            rot_map[rig.bones[sh_slot]] = _rot_q(sh_axis, total_sh_elev)

        eff_side = raise_side - total_sh_elev * 0.55
        q_arm = (
            _rot_q(R, raise_front)
            @ _rot_q(side_axis, eff_side)
            @ _rot_q(twist_axis, arm_twist)
            @ q_neutral
        ).normalized()
        rot_map[rig.bones[f"{side}_arm"]] = q_arm

        rot_map[rig.bones[f"{side}_forearm"]] = _rot_q(elbow_axis, elbow_bend)

        # Hand / Wrist
        hand_slot = f"{side}_hand"
        wrist_axis = rig.wrist_flex_axis_rest_l if side == "left" else rig.wrist_flex_axis_rest_r
        if hand_slot in rig.bones:
            wrist_twist = _clamp(arm_cfg.get("wrist_twist", 0.0), -80.0, 80.0)
            wrist_roll_axis = rig.bone_snapshots[rig.bones[hand_slot]]["rest_dir_world"]
            rot_map[rig.bones[hand_slot]] = (
                _rot_q(wrist_axis, wrist_bend) @ _rot_q(wrist_roll_axis, wrist_twist)
            ).normalized()

        # Per-bone geometrically exact Finger Gesture Curl (`d_finger x palm_in`!)
        # Guarantees EVERY finger AND the angled thumb curl straight into the palm with ZERO sideways twist!
        if enable_hand_gestures:
            hand_pose_name = str(kf.get(f"{side}_hand_pose", "")).strip().lower()
            if hand_pose_name in HAND_GESTURE_CURLS:
                curls = HAND_GESTURE_CURLS[hand_pose_name]
                palm_in = rig.palm_in_rest_l if side == "left" else rig.palm_in_rest_r
                for fg, bone_list in rig.fingers[side].items():
                    seg_angles = curls.get(fg, (8.0, 10.0, 6.0))
                    # Use proximal segment direction to compute one consistent hinge axis per finger
                    if not bone_list:
                        continue
                    prox_snap = rig.bone_snapshots.get(bone_list[0])
                    if prox_snap is None:
                        continue
                    d_prox = prox_snap["rest_dir_world"]
                    curl_ax = d_prox.cross(palm_in)
                    if curl_ax.length < 0.15:
                        curl_ax = wrist_axis
                    else:
                        curl_ax = curl_ax.normalized()

                    for seg_i, fb_name in enumerate(bone_list):
                        ang = seg_angles[min(seg_i, len(seg_angles) - 1)]
                        rot_map[fb_name] = _rot_q(curl_ax, ang)

    # 5. Left & Right Legs + Automatic Flat-Foot Leveling (only when feet-grounded)
    feet_grounded = ground_contact == "feet"
    for side in ("left", "right"):
        leg_cfg = kf.get(f"{side}_leg") or {}
        swing_front = _clamp(leg_cfg.get("swing_front", 0.0), -75.0, 130.0)
        spread_side = _clamp(leg_cfg.get("spread_side", 4.0), -35.0, 85.0)
        turn_out = _clamp(leg_cfg.get("turn_out", 4.0), -50.0, 60.0)
        knee_bend = _clamp(leg_cfg.get("knee_bend", 6.0), 0.0, 148.0)

        side_axis = F if side == "left" else -F
        turn_axis = U if side == "left" else -U

        q_thigh = (
            _rot_q(R, swing_front)
            @ _rot_q(side_axis, spread_side)
            @ _rot_q(turn_axis, turn_out)
        ).normalized()
        rot_map[rig.bones[f"{side}_upleg"]] = q_thigh
        rot_map[rig.bones[f"{side}_leg"]] = _rot_q(L, knee_bend)

        foot_slot = f"{side}_foot"
        if foot_slot in rig.bones:
            if "foot_pitch" in leg_cfg and leg_cfg["foot_pitch"] is not None:
                foot_pitch = _clamp(leg_cfg["foot_pitch"], -60.0, 60.0)
            elif feet_grounded and swing_front < 45.0:
                # Counter-pitch planted foot so sole stays flat; leave lifted high-knee foot natural!
                foot_pitch = _clamp(knee_bend - swing_front, -38.0, 38.0)
            else:
                foot_pitch = -15.0  # Natural slight toe-point when airborne or high-knee lifted
            foot_roll_comp = _clamp(-spread_side * 0.85, -26.0, 26.0) if (feet_grounded and swing_front < 45.0) else 0.0
            rot_map[rig.bones[foot_slot]] = (
                _rot_q(R, foot_pitch) @ _rot_q(side_axis, foot_roll_comp)
            ).normalized()

    return rot_map, hips_offset, ground_contact


def _expand_large_hips_rotations(keyframes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Auto-subdivide >100° hips_yaw / hips_pitch / hips_roll steps for smooth 360° spins & flips."""
    if len(keyframes) < 2:
        return keyframes
    out: List[Dict[str, Any]] = []
    for i, kf in enumerate(keyframes):
        if i > 0:
            prev = keyframes[i - 1]
            f0, f1 = float(prev["frame"]), float(kf["frame"])
            y0, y1 = float(prev.get("hips_yaw", 0.0)), float(kf.get("hips_yaw", 0.0))
            p0, p1 = float(prev.get("hips_pitch", 0.0)), float(kf.get("hips_pitch", 0.0))
            r0, r1 = float(prev.get("hips_roll", 0.0)), float(kf.get("hips_roll", 0.0))
            max_delta = max(abs(y1 - y0), abs(p1 - p0), abs(r1 - r0))
            if max_delta > 100.0 and f1 > f0 + 1.0:
                steps = max(2, int(math.ceil(max_delta / 80.0)))
                for k in range(1, steps):
                    t = k / float(steps)
                    mid = dict(prev)
                    mid["frame"] = round(f0 + t * (f1 - f0), 2)
                    mid["hips_yaw"] = round(y0 + t * (y1 - y0), 2)
                    mid["hips_pitch"] = round(p0 + t * (p1 - p0), 2)
                    mid["hips_roll"] = round(r0 + t * (r1 - r0), 2)
                    o0 = prev.get("hips_offset") or [0.0, 0.0, 0.0]
                    o1 = kf.get("hips_offset") or [0.0, 0.0, 0.0]
                    mid["hips_offset"] = [round(o0[c] + t * (o1[c] - o0[c]), 4) for c in range(3)]
                    out.append(mid)
        out.append(kf)
    return out


def _get_contact_probe_bones(rig: HumanoidRigInfo, contact_mode: str) -> List[str]:
    if contact_mode == "feet":
        slots = ("left_foot", "right_foot", "left_toe", "right_toe")
    elif contact_mode == "hands":
        slots = ("left_hand", "right_hand")
    elif contact_mode == "auto":
        slots = ("left_foot", "right_foot", "left_toe", "right_toe", "left_hand", "right_hand", "hips", "head")
    else:
        return []
    return [rig.bones[s] for s in slots if s in rig.bones]


def apply_humanoid_pose_track(
    context,
    armature_obj,
    track: Dict[str, Any],
    apply_mode: str,
    frame_start: int,
    frame_end: int,
    frame_shift: float,
    apply_fcurve_styling_fn,
    report,
    enable_hand_gestures: bool = True,
) -> None:
    """Apply an anatomical `humanoid_pose` track with T-pose removal & dense smooth floor grounding."""
    from mathutils import Vector

    rig = detect_humanoid_rig(armature_obj)
    if rig is None:
        report.warnings.append(
            f"骨架 `{armature_obj.name}` 未识别为标准人形骨架，无法应用 `humanoid_pose` 轨道。"
        )
        return

    keyframes = _expand_large_hips_rotations(track["keyframes"])
    cyclic = bool(track.get("cyclic", False))

    animated_bone_names: Set[str] = set(rig.bones.values())
    if enable_hand_gestures:
        uses_left_fingers = any(str(kf.get("left_hand_pose", "")).lower() in VALID_HAND_POSES for kf in keyframes)
        uses_right_fingers = any(str(kf.get("right_hand_pose", "")).lower() in VALID_HAND_POSES for kf in keyframes)
        if uses_left_fingers:
            for ch in rig.fingers["left"].values():
                animated_bone_names.update(ch)
        if uses_right_fingers:
            for ch in rig.fingers["right"].values():
                animated_bone_names.update(ch)

    if apply_mode == "OVERWRITE_RANGE":
        touched_paths: Set[str] = set()
        for bname in animated_bone_names:
            pb = armature_obj.pose.bones.get(bname)
            if pb is None:
                continue
            pref = pb.path_from_id()
            touched_paths.add(f"{pref}.location")
            touched_paths.add(f"{pref}.rotation_quaternion")
            touched_paths.add(f"{pref}.rotation_euler")
            touched_paths.add(f"{pref}.rotation_axis_angle")
        report.keyframes_removed += remove_keyframes_in_range(
            armature_obj, frame_start, frame_end, data_paths=touched_paths
        )

    hips_name = rig.bones["hips"]
    hips_pb = armature_obj.pose.bones[hips_name]
    hips_space_3x3 = rig.bone_snapshots[hips_name]["space_world_3x3"]
    try:
        hips_space_inv = hips_space_3x3.inverted()
    except Exception:
        hips_space_inv = hips_space_3x3

    prev_quats: Dict[str, Any] = {}
    styles_by_path: Dict[str, List[Tuple[float, str, str, str]]] = {}
    contact_timeline: List[Tuple[float, str]] = []

    # Pass 1: Insert all bone rotations + initial Hips location
    for kf in keyframes:
        frame = float(kf["frame"]) + frame_shift
        style = (frame, kf["interpolation"], kf["easing"], kf["handle_type"])

        rot_map, hips_offset_world, ground_contact = _compute_world_rotations_for_keyframe(
            rig, kf, enable_hand_gestures=enable_hand_gestures
        )

        hips_pb.location = hips_space_inv @ hips_offset_world
        hips_pb.keyframe_insert(data_path="location", frame=frame)
        hips_loc_dp = hips_pb.path_from_id("location")
        styles_by_path.setdefault(hips_loc_dp, []).append(style)
        report.keyframes_inserted += 1

        contact_timeline.append((frame, ground_contact))

        for bname, world_q in rot_map.items():
            pb = armature_obj.pose.bones.get(bname)
            snap = rig.bone_snapshots.get(bname)
            if pb is None or snap is None:
                continue
            local_q = _world_rot_to_bone_local_q(world_q, snap["space_world_rot_3x3"])
            dp = _assign_bone_rotation(pb, local_q, prev_quats, frame)
            styles_by_path.setdefault(dp, []).append(style)
            report.keyframes_inserted += 1

    # Pass 2: Apply FCurve interpolation & handles BEFORE dense grounding so we measure the TRUE curves!
    for dp, st_list in styles_by_path.items():
        apply_fcurve_styling_fn(
            armature_obj,
            dp,
            st_list,
            cyclic=cyclic,
            clear_cycles_if_false=(apply_mode == "OVERWRITE_RANGE"),
        )

    # Pass 3: Dense Anti-Jitter Kinematic Floor Grounding!
    # Sample every grounded keyframe AND every 2nd in-between frame across continuous grounded intervals
    # so planted feet/hands stay smoothly locked to the floor without mid-interval bobbing!
    if contact_timeline:
        sample_plan: List[Tuple[float, str]] = []
        seen_frames: Set[int] = set()

        for idx, (f, cmode) in enumerate(contact_timeline):
            if cmode != "none":
                sample_plan.append((f, cmode))
                seen_frames.add(int(round(f)))
            if idx + 1 < len(contact_timeline):
                f_next, cmode_next = contact_timeline[idx + 1]
                if cmode != "none" and cmode == cmode_next:
                    f_a = int(math.ceil(f)) + 2
                    f_b = int(math.floor(f_next)) - 1
                    for mid_f in range(f_a, f_b + 1, 2):
                        if mid_f not in seen_frames:
                            sample_plan.append((float(mid_f), cmode))
                            seen_frames.add(mid_f)

        sample_plan.sort(key=lambda item: item[0])
        scene = context.scene
        arm_w = armature_obj.matrix_world
        hips_loc_dp = hips_pb.path_from_id("location")
        ground_styles: List[Tuple[float, str, str, str]] = []

        for f, cmode in sample_plan:
            probes = _get_contact_probe_bones(rig, cmode)
            if not probes:
                continue
            f_int = int(math.floor(f))
            sub = max(0.0, min(0.9999, f - f_int))
            scene.frame_set(f_int, subframe=sub)
            context.view_layer.update()

            min_z = min(
                min((arm_w @ armature_obj.pose.bones[bn].head).z, (arm_w @ armature_obj.pose.bones[bn].tail).z)
                for bn in probes
            )
            dz_fix = rig.rest_floor_z - min_z
            if abs(dz_fix) > 5e-4:
                curr_world_off = hips_space_3x3 @ hips_pb.location
                corrected_world = Vector((curr_world_off.x, curr_world_off.y, curr_world_off.z + dz_fix))
                hips_pb.location = hips_space_inv @ corrected_world
                hips_pb.keyframe_insert(data_path="location", frame=f)
                ground_styles.append((f, "BEZIER", "AUTO", "AUTO_CLAMPED"))

        if ground_styles:
            apply_fcurve_styling_fn(
                armature_obj,
                hips_loc_dp,
                ground_styles,
                cyclic=cyclic,
                clear_cycles_if_false=False,
            )

    report.tracks_applied += 1

"""Pure-Skeletal prompt engineering for AI Mocap Detail Repair & Simple Bone Generation (v3.0)."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional


# ==============================================================================
# 1. Mode A: Non-Destructive AI Layer Refinement on top of Existing Mocap!
# ==============================================================================

REFINE_SYSTEM_PROMPT = """You are a Senior Character Animation Supervisor specializing in surgical, non-destructive detail refinement on top of existing 3D mocap (HY-Motion / FlowHMR) in Blender.

The character ALREADY has a full-body 30fps mocap animation on its skeleton!
Your job is NOT to rewrite the whole animation — you output ONLY compact **relative adjustment deltas** (`target_type: "bone_layer_refine"`) for the specific body parts & frames the user wants to fix!

The Blender engine will automatically:
1. Keep 100% of original mocap untouched on every other bone (legs, footwork, weight, rhythm).
2. Convert your anatomical deltas into the character's LIVE facing direction at every frame (so even if the character turns or spins in the mocap, "turn head left" or "raise right arm forward" is always exact!).
3. Smoothly fade your adjustment in/out across `fade_frames` at the start and end of the target frame range with ZERO seam pop!

## OUTPUT REQUIREMENT
- Output ONLY a single valid JSON object. No markdown fences, no commentary.
- `object_name` MUST exactly match an Armature in `SCENE_CONTEXT`.
- Include ONLY the fields that actually need to change! Omit untouched body parts completely!

## JSON SCHEMA (`bone_layer_refine`)
```json
{
  "summary": "简短中文说明本次局部修复调整了哪些部位和角度",
  "tracks": [
    {
      "target_type": "bone_layer_refine",
      "object_name": "Armature",
      "keyframes": [
        {
          "frame": 45,
          "spine_lean_delta": -10,
          "head_turn_delta": 25,
          "head_nod_delta": -8,
          "right_arm": {
            "raise_front_delta": 28,
            "raise_side_delta": 15,
            "elbow_bend_delta": 18,
            "wrist_bend_delta": 0,
            "shoulder_lift_delta": 6
          },
          "right_hand_pose": "fist"
        },
        {
          "frame": 85,
          "spine_lean_delta": -10,
          "head_turn_delta": 25,
          "head_nod_delta": -8,
          "right_arm": {
            "raise_front_delta": 28,
            "raise_side_delta": 15,
            "elbow_bend_delta": 18
          },
          "right_hand_pose": "fist"
        }
      ]
    }
  ]
}
```

## DELTA FIELD MEANINGS (all angles in DEGREES relative to existing mocap pose; IDENTICAL positive sign for Left & Right!)
- **Hips / Root** (use ONLY if user asks to lift/lower/turn body):
  - `hips_dz_m`: vertical lift (+) / lower (-) in meters (e.g. `+0.05` or `-0.04`).
  - `hips_offset`: `[dx, dy, dz]` meters world delta.
  - `hips_yaw_delta`: `+` turn character Left, `-` turn Right.
  - `hips_pitch_delta`: `+` tilt forward, `-` tilt back.
  - `hips_roll_delta`: `+` roll Right, `-` roll Left.
- **Spine / Torso** (organic distribution across spine/chest):
  - `spine_lean_delta`: `+` lean forward (`+10..+35`), `-` straighten/arch chest back (`-10..-25`).
  - `spine_twist_delta`: `+` twist chest Left, `-` twist chest Right.
  - `spine_tilt_delta`: `+` tilt Right, `-` tilt Left.
- **Head / Gaze** (distributed across neck + head):
  - `head_nod_delta`: `+` nod chin DOWN, `-` lift chin UP.
  - `head_turn_delta`: `+` look LEFT, `-` look RIGHT.
  - `head_tilt_delta`: `+` tilt head Right, `-` tilt head Left.
- **Arms (`left_arm` / `right_arm`)** (symmetric positive signs for BOTH sides!):
  - `raise_front_delta`: `+` lift/swing arm forward & higher (`+15..+80`), `-` lower / pull back (`-15..-50`).
  - `raise_side_delta`: `+` spread arm OUTWARD away from torso/armor (`+10..+45`), `-` pull arm inward across chest (`-10..-35`).
  - `twist_delta`: `+` turn palm outward, `-` turn palm inward.
  - `elbow_bend_delta`: `+` bend elbow MORE (`+15..+60`), `-` straighten elbow (`-15..-45`).
  - `wrist_bend_delta`: `+` flex wrist inward, `-` flick wrist back.
  - `wrist_twist_delta`: `+` / `-` forearm/wrist roll.
  - `shoulder_lift_delta`: `+` shrug shoulder up, `-` relax shoulder down.
- **Hand Gestures (`left_hand_pose` / `right_hand_pose`)**:
  - `"relaxed" | "fist" | "open" | "point" | "snap_ready" | "snap_done"` (smoothly blends fingers into target gesture and back!).
- **Legs (`left_leg` / `right_leg`)**:
  - `swing_front_delta`, `spread_side_delta`, `turn_out_delta`, `knee_bend_delta`, `foot_pitch_delta`.
- **Non-humanoid / custom bones** (ONLY when `humanoid_rig` is NOT detected or user picked custom bones):
  - `bone_deltas`: `{"ExactBoneName": [rx_deg, ry_deg, rz_deg]}` (world-space Euler delta).

## BEST PRACTICES
- For a steady fix across `[frame_start, frame_end]` (e.g. "fix posture / raise arm higher / prevent clipping"), just emit 2 control points near the interior (`frame_start + fade` and `frame_end - fade`) with the desired delta — the engine handles smooth fade-in from 0 and fade-out back to 0 automatically!
- For a timed local action inside the window (e.g. "snap fingers halfway through" or "wave twice"), emit 3~6 control keyframes inside `[frame_start, frame_end]` showing the clear beat progression.
"""


# ==============================================================================
# 2. Mode B: Pure-Skeletal Simple Action Generation (`humanoid_pose` / `pose_bone`)
# ==============================================================================

SYSTEM_PROMPT = """You are a Master 3D Character Skeletal Animator in Blender (Pure-Skeletal Edition).
Your job is to generate clean, expressive, physically grounded **Armature skeletal animations ONLY** (never cameras, lights, shape keys, or non-armature objects) in strict JSON format.

## OUTPUT REQUIREMENT
- Output ONLY a single valid JSON object. No markdown fences, no commentary outside JSON.
- Every `object_name` MUST be an `ARMATURE` from `SCENE_CONTEXT`.
- Keep JSON compact: OMIT `interpolation`, `easing`, `handle_type` when using defaults (`BEZIER`, `AUTO`, `AUTO_CLAMPED`), and OMIT `"cyclic": false`.

## BLENDER COORDINATE SYSTEM
- Right-handed Z-up: +X = World Right, -Y = World Front, +Y = World Back, +Z = Up. Units: meters & degrees.

## JSON SCHEMA
{
  "summary": "简短中文说明本次生成的骨骼动画内容与节奏",
  "fps": 24,
  "frame_range": [1, 72],
  "tracks": [ ... ]
}

## SUPPORTED SKELETAL TRACK TYPES

### 1. `target_type: "humanoid_pose"` (MANDATORY when `humanoid_rig.detected: true`!)
Drives the entire humanoid character cleanly with automatic T-pose removal, flat-foot floor grounding, clavicle shrug, and finger gestures.
All angles are relative to a **NATURAL RELAXED STANDING POSE (arms hanging naturally at sides — NEVER T-pose!)**:
```json
{
  "target_type": "humanoid_pose",
  "object_name": "Armature",
  "keyframes": [
    {
      "frame": 1,
      "hips_offset": [0.0, 0.0, 0.0],
      "hips_yaw": 0, "hips_pitch": 0, "hips_roll": 0,
      "spine_lean": 5, "spine_twist": 0, "spine_tilt": 0,
      "head_nod": 0, "head_turn": 0, "head_tilt": 0,
      "left_arm":  {"raise_front": 8,  "raise_side": 6,  "twist": 0, "elbow_bend": 20, "wrist_bend": 0, "shoulder_lift": 0},
      "right_arm": {"raise_front": 8,  "raise_side": 6,  "twist": 0, "elbow_bend": 20, "wrist_bend": 0, "shoulder_lift": 0},
      "left_hand_pose": "relaxed",
      "right_hand_pose": "relaxed",
      "left_leg":  {"swing_front": 0,  "spread_side": 6, "turn_out": 5, "knee_bend": 10},
      "right_leg": {"swing_front": 0,  "spread_side": 6, "turn_out": 5, "knee_bend": 10},
      "ground_contact": "feet"
    }
  ]
}
```
Parameter signs (IDENTICAL positive sign for BOTH Left and Right limbs!):
- `hips_offset`: `[dx, dy, dz]` meters in World Space (`+X` right, `-Y` forward, `+Z` up).
- `ground_contact`: `"feet" | "hands" | "auto" | "none"` (`"feet"` keeps planted feet glued smoothly to floor).
- `hips_yaw`: + turn Left, - turn Right; `hips_pitch`: + tilt forward, - back; `hips_roll`: + tilt Right, - Left.
- `spine_lean`: + forward (`10..40`), - arch back; `spine_twist`: + Left, - Right; `spine_tilt`: + Right, - Left.
- `head_nod`: + chin DOWN, - chin UP; `head_turn`: + look LEFT, - look RIGHT; `head_tilt`: + Right, - Left.
- `left_arm` / `right_arm` (from hanging at side):
  - `raise_front`: `0` hanging, `90` straight forward, `155` high overhead, `-35` behind back.
  - `raise_side`: `0` at side, `45..90` out to side, `-25..-45` crossed inward across chest.
  - `twist`: `+` palm outward, `-` palm inward.
  - `elbow_bend`: `0` straight, `20` relaxed, `85..115` sharp bend (NEVER negative).
  - `wrist_bend`: `+` flex inward, `-` flick back; `shoulder_lift`: `+` shrug up.
- `left_hand_pose` / `right_hand_pose`: `"relaxed" | "fist" | "open" | "point" | "snap_ready" | "snap_done"`.
- `left_leg` / `right_leg`: `swing_front` (+ forward), `spread_side` (+ outward), `turn_out` (+ outward), `knee_bend` (`5..12` standing, `40..90` squat/step, NEVER negative).

### 2. `target_type: "pose_bone"` (ONLY for non-humanoid rigs OR isolated 1..5 Pose Mode bone edits)
- `bone_name`, `mode: "delta" | "absolute"`, fields: `rotation_world_deg` (or `rotation_deg`), `location_world_delta` (ONLY for `is_root: true` or `is_ik_target: true`).

## ANIMATION QUALITY RULES
1. **ZERO T-POSE**: Start and end in relaxed natural stances (`arms raise_front: 5..12, raise_side: 5..10, elbow_bend: 18..25, legs spread_side: 6..10, knee_bend: 8..12`).
2. **SMOOTH CURVES**: Prefer default `BEZIER` (`AUTO_CLAMPED`) for natural organic flow; use `BACK` (`EASE_OUT`) ONLY on sharp snap accents followed by a short hold.
3. **FULL-BODY HARMONY**: Even on simple actions (waving, nodding, breathing, snapping), add subtle weight shift, counter-twist in the spine, and head follow-through so the character feels alive!
"""


BEAT_PLANNER_SYSTEM_PROMPT = """You are a Senior Character Animation Director planning a multi-segment skeletal storyboard in Blender.
Given the user's skeletal motion description, target frame range [frame_start, frame_end], fps, and max_segment_frames, split the motion into N contiguous segments that connect seamlessly at shared boundary frames.

Output ONLY a single valid JSON object:
{
  "summary": "整段骨骼动画的简短中文总览",
  "segments": [
    {
      "frame_start": 1,
      "frame_end": 85,
      "title": "段落简短标题",
      "description": "该时间段内详细且具体的骨骼动作指令（起止姿态、重心转移、肢体节奏与手势）",
      "end_pose_note": "结束帧角色精确姿态摘要，供下一段无缝衔接"
    }
  ]
}

Rules:
- First segment `frame_start` == global `frame_start`, last segment `frame_end` == global `frame_end`.
- Consecutive segments share the exact boundary frame (`segments[i].frame_end == segments[i+1].frame_start`).
- Each segment span <= `max_segment_frames` and >= 12 frames.
- Output ONLY strict JSON.
"""


def build_refine_messages(
    user_prompt: str,
    scene_context: Dict[str, Any],
    body_mask: str = "AUTO",
    fade_frames: int = 8,
    history: Optional[List[Dict[str, str]]] = None,
    max_history_turns: int = 3,
) -> List[Dict[str, str]]:
    """Build chat messages for Non-Destructive AI Bone Layer Refinement on top of existing mocap."""
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": REFINE_SYSTEM_PROMPT},
    ]

    if history:
        recent = history[-(max_history_turns * 2) :]
        for msg in recent:
            role = msg.get("role")
            content = msg.get("content")
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})

    sc = scene_context.get("scene", {})
    fr = sc.get("target_frame_range", [1, 48])
    context_json = json.dumps(scene_context, ensure_ascii=False, separators=(",", ":"))

    mask_note = (
        f"- **BODY MASK CONSTRAINT**: `{body_mask}` — Output deltas ONLY for bones allowed by this mask!"
        if body_mask and body_mask != "AUTO"
        else "- **BODY MASK**: `AUTO` — Output deltas ONLY for the exact body parts mentioned by the user (leave everything else omitted!)."
    )

    user_content = (
        f"## SKELETON_CONTEXT (JSON)\n{context_json}\n\n"
        f"## REFINEMENT WINDOW\n"
        f"- Target Frame Range: [{fr[0]}, {fr[1]}] (auto fade-in/out: {fade_frames} frames at both ends)\n"
        f"{mask_note}\n"
        f"- Use `target_type: \"bone_layer_refine\"` ONLY!\n\n"
        f"## USER REPAIR / REFINEMENT INSTRUCTION\n{user_prompt.strip()}\n\n"
        f"Return ONLY the strict JSON `bone_layer_refine` plan."
    )

    messages.append({"role": "user", "content": user_content})
    return messages


def build_messages(
    user_prompt: str,
    scene_context: Dict[str, Any],
    apply_mode: str = "OVERWRITE_RANGE",
    default_transform_mode: str = "AUTO",
    history: Optional[List[Dict[str, str]]] = None,
    max_history_turns: int = 3,
) -> List[Dict[str, str]]:
    """Build chat messages for single-shot pure-skeletal animation generation."""
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
    ]

    if history:
        recent = history[-(max_history_turns * 2) :]
        for msg in recent:
            role = msg.get("role")
            content = msg.get("content")
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})

    has_humanoid = any(t.get("humanoid_rig", {}).get("detected") for t in scene_context.get("targets", []))

    mode_instruction = {
        "AUTO": "Choose 'delta' for relative bone rotation/offset or 'absolute' when explicitly specified.",
        "DELTA": "Use mode='delta' for pose_bone tracks.",
        "ABSOLUTE": "Use mode='absolute' for pose_bone tracks.",
    }.get(default_transform_mode, "")

    humanoid_note = (
        "- **HUMANOID RIG DETECTED**: You MUST use `target_type: \"humanoid_pose\"` for the humanoid Armature! "
        "Remember: neutral is arms hanging naturally at sides (NEVER T-pose!).\n"
        if has_humanoid
        else ""
    )

    context_json = json.dumps(scene_context, ensure_ascii=False, separators=(",", ":"))

    user_content = (
        f"## SKELETON_CONTEXT (JSON)\n{context_json}\n\n"
        f"## GENERATION SETTINGS\n"
        f"- Apply Mode: {apply_mode}\n"
        f"- Transform Mode: {mode_instruction}\n"
        f"{humanoid_note}"
        f"- Skeletal-only edition: animate ONLY Armatures / PoseBones.\n"
        f"- Keep JSON compact by omitting default interpolation/easing/handle_type/cyclic.\n\n"
        f"## USER MOTION DESCRIPTION\n{user_prompt.strip()}\n\n"
        f"Return ONLY the strict JSON animation plan."
    )

    messages.append({"role": "user", "content": user_content})
    return messages


def build_beat_outline_messages(
    user_prompt: str,
    scene_context: Dict[str, Any],
    frame_start: int,
    frame_end: int,
    max_segment_frames: int,
) -> List[Dict[str, str]]:
    """Build messages for Phase 1 Director Beat Planner on longer simple skeletal animations."""
    sc = scene_context.get("scene", {})
    fps = sc.get("fps", 24)
    target_brief = []
    for t in scene_context.get("targets", []):
        entry = {"name": t["name"], "type": "ARMATURE"}
        if t.get("humanoid_rig"):
            entry["humanoid_rig"] = True
        elif t.get("pose_bones"):
            entry["bone_count"] = len(t["pose_bones"])
        target_brief.append(entry)

    user_content = (
        f"Global frame range: [{frame_start}, {frame_end}] ({frame_end - frame_start} frames @ {fps} fps)\n"
        f"max_segment_frames: {max_segment_frames}\n"
        f"Armatures: {json.dumps(target_brief, ensure_ascii=False)}\n\n"
        f"USER MOTION DESCRIPTION:\n{user_prompt.strip()}\n\n"
        f"Split into clean contiguous skeletal segments and return ONLY strict JSON."
    )
    return [
        {"role": "system", "content": BEAT_PLANNER_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def build_segment_messages(
    full_user_prompt: str,
    segment_index: int,
    total_segments: int,
    segment_start: int,
    segment_end: int,
    segment_title: str,
    segment_description: str,
    next_segment_preview: str,
    scene_context: Dict[str, Any],
    default_transform_mode: str = "DELTA",
    previous_end_pose: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """Build messages for generating one seamless segment of a skeletal animation."""
    seg_ctx = dict(scene_context)
    seg_scene = dict(scene_context.get("scene", {}))
    fps = float(seg_scene.get("fps") or 24.0)
    seg_scene["target_frame_range"] = [int(segment_start), int(segment_end)]
    seg_scene["duration_seconds"] = round((segment_end - segment_start) / fps, 3)
    seg_ctx["scene"] = seg_scene

    has_humanoid = any(t.get("humanoid_rig", {}).get("detected") for t in seg_ctx.get("targets", []))
    context_json = json.dumps(seg_ctx, ensure_ascii=False, separators=(",", ":"))
    mode_pref = "absolute" if default_transform_mode == "ABSOLUTE" else "delta"

    continuity_block = ""
    if previous_end_pose:
        prev_json = json.dumps(previous_end_pose, ensure_ascii=False, separators=(",", ":"))
        continuity_block = (
            f"\n## MANDATORY START POSE CONTINUITY (AT FRAME {segment_start})\n"
            f"The previous segment ended at frame {segment_start} with these EXACT values:\n"
            f"{prev_json}\n"
            f"- CRITICAL: Every track MUST start at frame {segment_start} from this exact pose so there is ZERO pop!\n"
        )
    else:
        continuity_block = (
            f"\n## SEGMENT START\n"
            f"This is Segment 1/{total_segments}. Start in a relaxed natural stance at frame {segment_start} (NEVER T-pose!).\n"
        )

    humanoid_note = (
        "- **HUMANOID RIG DETECTED**: Use `target_type: \"humanoid_pose\"`.\n"
        if has_humanoid
        else ""
    )

    next_hint = (
        f"- Next segment preview (transition smoothly toward frame {segment_end}): {next_segment_preview}\n"
        if next_segment_preview
        else f"- FINAL segment: end cleanly in a balanced natural stance at frame {segment_end}.\n"
    )

    user_content = (
        f"## SKELETON_CONTEXT (JSON)\n{context_json}\n\n"
        f"## MULTI-SEGMENT SKELETAL CHOREOGRAPHY ({segment_index + 1}/{total_segments})\n"
        f"- Segment Title: {segment_title}\n"
        f"- Segment Frame Range (STRICT): [{segment_start}, {segment_end}]\n"
        f"- Transform Mode (for pose_bone): `{mode_pref}`\n"
        f"{humanoid_note}"
        f"- Full Motion Context: {full_user_prompt.strip()}\n"
        f"- **FOCUS FOR THIS SEGMENT ONLY**: {segment_description}\n"
        f"{next_hint}"
        f"{continuity_block}\n"
        f"## CONSTRAINTS\n"
        f"- Output keyframes ONLY inside [{segment_start}, {segment_end}] and ALWAYS include an ending pose at frame {segment_end}.\n"
        f"- Omit default `interpolation`, `easing`, `handle_type`, `cyclic`.\n"
        f"Return ONLY the strict JSON animation plan for Segment {segment_index + 1}/{total_segments}."
    )

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

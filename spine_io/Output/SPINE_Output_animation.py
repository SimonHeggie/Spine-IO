"""Read the action assigned to a Blender ID and export planar FK timelines."""

import math

from bpy_extras.anim_utils import action_get_channelbag_for_slot
from mathutils import Quaternion


# Preserve the existing rig's local-axis conventions.
AXIS_MAP = {
    "loc_to_spine": {"x_index": 1, "y_index": 0},
    "rot_euler_index": 2,
    "scale_to_spine": {"x_index": 0, "y_index": 2},
    "per_bone_rot_euler_index": {},
}


def action_curves(owner):
    """Read only the channels for this ID's assigned slot, without creating data."""
    data = owner.animation_data
    if not data or not data.action:
        return ()
    action = data.action
    if action.is_action_layered:
        if data.action_slot is None:
            return ()
        bag = action_get_channelbag_for_slot(action, data.action_slot)
        return bag.fcurves if bag else ()
    return getattr(action, "fcurves", ())


def frame_seconds(frame, start, fps):
    return round(max(0, frame - start) / fps, 8)


def _channels(curves, transform, fields, start, fps, legacy, defaults):
    """Write a timeline, sampling when multiple channels need independent interpolation."""
    active = [curve for curve in curves if curve and not curve.mute and curve.is_valid]
    points = [{point.co.x: point for point in curve.keyframe_points} for curve in active]
    frames = {frame for knots in points for frame in knots}
    frames.update(point.co.x for curve in active for point in curve.sampled_points)
    if not frames:
        return []
    frames.add(start)
    frames = sorted(frame for frame in frames if frame >= start)

    def values(frame):
        return [
            transform(curve.evaluate(frame)) if curve in active else default
            for curve, default in zip(curves, defaults)
        ]

    def interpolation(frame, next_frame, a, b):
        shapes = []
        controls = []
        for curve, av, bv in zip(curves, a, b):
            if curve not in active:
                controls.extend(_linear_handles(frame, next_frame, av, bv))
                continue
            knots = points[active.index(curve)]
            left, right = knots.get(frame), knots.get(next_frame)
            if not left or not right or any(not mod.mute for mod in curve.modifiers):
                if not knots or min(knots) >= next_frame or max(knots) <= frame:
                    controls.extend(_linear_handles(frame, next_frame, av, bv))
                    continue
                return "sample", None
            shape = left.interpolation
            shapes.append(shape)
            if shape == "BEZIER":
                controls.extend((left.handle_right.x, transform(left.handle_right.y),
                                 right.handle_left.x, transform(right.handle_left.y)))
            elif shape in {"CONSTANT", "LINEAR"}:
                controls.extend(_linear_handles(frame, next_frame, av, bv))
            else:
                return "sample", None

        if "CONSTANT" in shapes:
            return ("stepped", None) if all(shape == "CONSTANT" for shape in shapes) else ("sample", None)
        if "BEZIER" not in shapes:
            return "linear", None

        if not legacy:
            for i in range(0, len(controls), 2):
                controls[i] = frame_seconds(controls[i], start, fps)
            return "bezier", [round(value, 8) for value in controls]

        handles = [controls[i:i + 4] for i in range(0, len(controls), 4)]
        normalized = [
            ((cx1 - frame) / (next_frame - frame), (cy1 - av) / (bv - av),
             (cx2 - frame) / (next_frame - frame), (cy2 - av) / (bv - av))
            for av, bv, (cx1, cy1, cx2, cy2) in zip(a, b, handles)
            if abs(bv - av) > 1e-8
        ]
        if normalized and all(
            max(abs(x - y) for x, y in zip(normalized[0], shape)) < 1e-5
            for shape in normalized
        ):
            return "bezier", [round(value, 8) for value in normalized[0]]
        return "sample", None

    def key(frame, vals):
        return {"time": frame_seconds(frame, start, fps),
                **{field: round(value, 6) for field, value in zip(fields, vals)}}

    keys = []
    for frame, next_frame in zip(frames, frames[1:]):
        a, b = values(frame), values(next_frame)
        record = key(frame, a)
        mode, curve = interpolation(frame, next_frame, a, b)
        if mode == "stepped":
            record["curve"] = "stepped"
        elif mode == "bezier":
            if legacy:
                record.update(zip(("curve", "c2", "c3", "c4"), curve))
            else:
                record["curve"] = curve
        keys.append(record)
        if mode == "sample":
            # Include whole scene frames, plus original fractional keys.
            keys.extend(key(f, values(f)) for f in range(math.floor(frame) + 1, math.ceil(next_frame)))
    keys.append(key(frames[-1], values(frames[-1])))
    return keys


def _linear_handles(frame, next_frame, a, b):
    return (frame + (next_frame - frame) / 3, a + (b - a) / 3,
            next_frame - (next_frame - frame) / 3, b - (b - a) / 3)


def _sample_planar_rotation(channels, axis, start, fps, field, axis_angle):
    """Sample the rotation around the exported axis from quaternion or axis-angle keys."""
    active = [curve for curve in channels if curve and not curve.mute and curve.is_valid]
    frames = {point.co.x for curve in active
              for points in (curve.keyframe_points, curve.sampled_points) for point in points}
    if not frames:
        return []
    frames.update(range(math.ceil(start), math.ceil(max(frames)) + 1))
    frames.add(start)
    defaults = (0, 0, 1, 0) if axis_angle else (1, 0, 0, 0)
    keys = []
    previous = 0.0
    for frame in sorted(frame for frame in frames if frame >= start):
        values = [curve.evaluate(frame) if curve in active else default
                  for curve, default in zip(channels, defaults)]
        if axis_angle:
            quat = Quaternion(values[1:], values[0]) if any(values[1:]) else Quaternion()
        else:
            quat = Quaternion(values)
        projected = math.degrees(2 * math.atan2(quat[axis + 1], quat.w))
        angle = previous + (projected - previous + 180) % 360 - 180
        keys.append({"time": frame_seconds(frame, start, fps), field: round(angle, 6)})
        previous = angle
    return keys


def build_animations(arm, scale, start, fps, *, legacy=False):
    curves = {(curve.data_path, curve.array_index): curve for curve in action_curves(arm)}
    if not curves:
        return {}

    bones = {}
    for bone in arm.pose.bones:
        timelines = {}
        for prop, kind, transform, default in (
            ("location", "translate", lambda v: v * scale, 0.0),
            ("scale", "scale", float, 1.0),
        ):
            axes = AXIS_MAP["loc_to_spine" if prop == "location" else "scale_to_spine"]
            indices = (axes["x_index"], axes["y_index"])
            path = bone.path_from_id(prop)
            channels = [curves.get((path, index)) for index in indices]
            if legacy or all(channels):
                keys = _channels(channels, transform, ("x", "y"), start, fps,
                                 legacy, (default, default))
                if keys:
                    timelines[kind] = keys
            else:
                for axis, curve in zip(("x", "y"), channels):
                    keys = _channels([curve], transform, ("value",), start, fps,
                                     False, (default,))
                    if keys:
                        timelines[kind + axis] = keys

        rot_index = AXIS_MAP["per_bone_rot_euler_index"].get(
            bone.name, AXIS_MAP["rot_euler_index"]
        )
        field = "angle" if legacy else "value"
        if bone.rotation_mode in {"QUATERNION", "AXIS_ANGLE"}:
            axis_angle = bone.rotation_mode == "AXIS_ANGLE"
            path = bone.path_from_id("rotation_axis_angle" if axis_angle else "rotation_quaternion")
            rotation = _sample_planar_rotation([curves.get((path, index)) for index in range(4)],
                                               rot_index, start, fps, field, axis_angle)
        else:
            path = bone.path_from_id("rotation_euler")
            rotation = _channels([curves.get((path, rot_index))], math.degrees,
                                 (field,), start, fps, legacy, (0.0,))
        if rotation:
            timelines["rotate"] = rotation

        if timelines:
            bones[bone.name] = timelines

    return {arm.animation_data.action.name: {"bones": bones}} if bones else {}

"""Serialization for the supported Spine and DragonBones JSON profiles."""

import math
import os
from pathlib import Path


DEFAULT_FORMAT = "SPINE_43"
SPINE_VERSIONS = {
    "SPINE_43": "4.3.39-beta",
    "SPINE_42": "4.2.0",
    "SPINE_38": "3.8.99",
}
EXPORT_FORMATS = (
    ("SPINE_43", "Spine 4.3.39-beta", "Original Spine IO target"),
    ("SPINE_42", "Spine 4.2", "Spine 4.2 JSON, also supported by Rigby2D"),
    ("SPINE_38", "Spine 3.8", "Spine 3.8 JSON, also supported by Rigby2D"),
    ("DRAGONBONES_55", "DragonBones 5.5", "DragonBones JSON, as used by COA Tools and read by Rigby2D"),
)


def export_path(path, profile):
    path = Path(path)
    if path.suffix.lower() != ".json":
        path = path.with_suffix(".json")
    if profile == "DRAGONBONES_55" and not path.stem.lower().endswith("_ske"):
        path = path.with_name(f"{path.stem}_ske.json")
    return path


def serialize(document, profile, name, fps, json_dir):
    if profile == "DRAGONBONES_55":
        return _dragonbones(document, name, fps)
    document["skeleton"]["spine"] = SPINE_VERSIONS[profile]
    _set_spine_image_root(document, json_dir)
    return document


def _set_spine_image_root(document, json_dir):
    """Split loose image locations into the Spine Images path and attachment paths."""
    attachments = [
        attachment
        for skin in document["skins"]
        for slot in skin["attachments"].values()
        for attachment in slot.values()
    ]
    if not attachments:
        return

    json_dir = Path(os.path.abspath(json_dir))
    paths = [Path(os.path.abspath(json_dir / attachment["path"])) for attachment in attachments]
    texture_dir = json_dir / "textures"
    if all(path.is_relative_to(texture_dir) for path in paths):
        image_dir = texture_dir
    else:
        image_dir = Path(os.path.commonpath([path.parent for path in paths]))

    relative_root = Path(os.path.relpath(image_dir, json_dir)).as_posix()
    if relative_root == ".":
        images = "./"
    elif relative_root == ".." or relative_root.startswith("../"):
        images = relative_root + "/"
    else:
        images = f"./{relative_root}/"
    document["skeleton"]["images"] = images
    for attachment, path in zip(attachments, paths):
        attachment["path"] = path.relative_to(image_dir).as_posix()


def _db_transform(x=0, y=0, angle=0):
    return {"x": x, "y": -y, "skX": -angle, "skY": -angle}


def _db_mesh(name, mesh, slot_matrix, world):
    from mathutils import Vector

    inverse = slot_matrix.inverted()
    display = {
        "name": name,
        "path": mesh["path"],
        "type": "mesh",
        "width": mesh["width"],
        "height": mesh["height"],
        "uvs": mesh["uvs"],
        "triangles": list(mesh["triangles"]),
        "edges": [index // 2 for index in mesh.get("edges", ())],
    }
    vertices = mesh["vertices"]
    if len(vertices) == len(mesh["uvs"]):
        display["vertices"] = [(-value if index % 2 else value)
                               for index, value in enumerate(vertices)]
        return display

    weights, points, bindings = [], [], set()
    stream = iter(vertices)
    for count in stream:
        weights.append(count)
        x = y = 0.0
        for _ in range(count):
            index, lx, ly, weight = (next(stream) for _ in range(4))
            bindings.add(index)
            weights.extend((index, weight))
            px, py, _ = world[index] @ Vector((lx, -ly, 1))
            x += px * weight
            y += py * weight
        local_x, local_y, _ = inverse @ Vector((x, y, 1))
        points.extend((round(local_x, 6), round(local_y, 6)))
    display["vertices"] = points
    display["weights"] = weights
    display["slotPose"] = _db_matrix(slot_matrix)
    display["bonePose"] = [
        value for index in sorted(bindings) for value in (index, *_db_matrix(world[index]))
    ]
    return display


def _db_matrix(matrix):
    return [round(matrix[row][col], 8)
            for row, col in ((0, 0), (1, 0), (0, 1), (1, 1), (0, 2), (1, 2))]


def _db_frames(keys, fps, duration, convert, *, tween=False):
    # DragonBones timelines are frame durations, with their first key at zero.
    by_frame = {round(key["time"] * fps): key for key in keys}
    if not by_frame:
        return []
    by_frame.setdefault(0, by_frame[min(by_frame)])
    starts = sorted(by_frame)
    frames = []
    for frame, following in zip(starts, (*starts[1:], duration)):
        key = by_frame[frame]
        result = {"duration": max(1, following - frame), **convert(key)}
        curve = key.get("curve")
        if tween and isinstance(curve, (int, float)):
            result["curve"] = [curve, key["c2"], key["c3"], key["c4"]]
        elif tween and curve != "stepped":
            result["tweenEasing"] = 0
        frames.append(result)
    return frames


def _dragonbones(document, name, fps):
    from mathutils import Matrix, Vector

    fps = max(1, round(fps))
    bones, slots, displays, world, animations = [], [], [], [], []
    bone_indices = {}
    for bone in document["bones"]:
        transform = _db_transform(bone.get("x", 0), bone.get("y", 0), bone.get("rotation", 0))
        matrix = Matrix.Translation(Vector((transform["x"], transform["y"], 0))) @ Matrix.Rotation(
            math.radians(transform["skY"]), 4, 'Z'
        )
        local = Matrix(((matrix[0][0], matrix[0][1], matrix[0][3]),
                        (matrix[1][0], matrix[1][1], matrix[1][3]), (0, 0, 1)))
        parent = bone.get("parent")
        world.append(world[bone_indices[parent]] @ local if parent is not None else local)
        bone_indices[bone["name"]] = len(bones)
        bones.append({"name": bone["name"], "length": bone["length"], "transform": transform,
                      **({"parent": parent} if parent is not None else {})})

    indices = {}
    for slot in document["slots"]:
        slot_name = slot["name"]
        meshes = document["skins"][0]["attachments"].get(slot_name, {})
        indices[slot_name] = {key: index for index, key in enumerate(meshes)}
        slots.append({"name": slot_name, "parent": slot["bone"],
                      "displayIndex": indices[slot_name].get(slot.get("attachment"), -1),
                      "blendMode": {"additive": "add"}.get(slot.get("blend"), slot.get("blend", "normal"))})
        displays.append({"name": slot_name, "display": [
            _db_mesh(key, mesh, world[bone_indices[slot["bone"]]], world)
            for key, mesh in meshes.items()
        ]})

    for clip_name, clip in document["animations"].items():
        time = max((key["time"] for section in ("bones", "slots")
                    for timelines in clip.get(section, {}).values()
                    for keys in timelines.values() for key in keys), default=0)
        duration = round(time * fps) + 1
        animation = {"name": clip_name, "duration": duration, "playTimes": 1, "bone": [], "slot": []}
        for bone_name, timelines in clip.get("bones", {}).items():
            result = {"name": bone_name}
            if "translate" in timelines:
                result["translateFrame"] = _db_frames(timelines["translate"], fps, duration,
                                                     lambda k: {"x": k["x"], "y": -k["y"]}, tween=True)
            if "rotate" in timelines:
                result["rotateFrame"] = _db_frames(timelines["rotate"], fps, duration,
                                                  lambda k: {"rotate": -k["angle"]}, tween=True)
            if "scale" in timelines:
                result["scaleFrame"] = _db_frames(timelines["scale"], fps, duration,
                                                  lambda k: {"x": k["x"], "y": k["y"]}, tween=True)
            animation["bone"].append(result)
        for slot_name, timelines in clip.get("slots", {}).items():
            animation["slot"].append({"name": slot_name, "displayFrame": _db_frames(
                timelines["attachment"], fps, duration,
                lambda k: {"value": indices[slot_name].get(k.get("name"), -1)}
            )})
        animations.append(animation)

    header = document["skeleton"]
    bounds = {"x": header["x"], "y": -(header["y"] + header["height"]),
              "width": header["width"], "height": header["height"]}
    return {"name": name, "version": "5.5", "compatibleVersion": "5.5", "frameRate": fps,
            "armature": [{"name": name, "type": "Armature", "frameRate": fps, "bone": bones,
                          "aabb": bounds, "slot": slots,
                          "skin": [{"name": "default", "slot": displays}],
                          "animation": animations}]}

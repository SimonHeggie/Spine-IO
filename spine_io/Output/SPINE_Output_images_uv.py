import os
import re
import shutil
from pathlib import Path

import bpy

from ..Edit.BLENDER_Edit_BLEND_MODE import image_texture
from .SPINE_Output_animation import frame_seconds
from .SPINE_Output_config import IMG_EXTS, PRESERVE_PARENT_DIRS


def object_texture(obj):
    return image_texture(obj.material_slots[0].material) if obj.material_slots else None


def first_image_and_uvmap_for_obj(obj):
    node = object_texture(obj)
    if node is None:
        return None
    image = node.image
    vector = node.inputs.get("Vector")
    uv_node = vector.links[0].from_node if vector and vector.is_linked else None
    uv_map = uv_node.uv_map if uv_node and uv_node.type == "UVMAP" else None
    path = image_path(image)
    size = tuple(image.size)
    if image.source == 'SEQUENCE' and path and path.is_file():
        size = texture_size(path)
    return (Path(image.name).stem, path, uv_map, size if all(size) else None)


def image_path(image):
    raw = image.filepath_raw or image.filepath
    if raw:
        path = Path(bpy.path.abspath(raw, library=image.library)).resolve()
        if path.suffix.lower() in IMG_EXTS:
            return path
    return None


def texture_size(path):
    """Read a drawing's own dimensions without changing the sequence datablock."""
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        return tuple(image.size)
    finally:
        bpy.data.images.remove(image)


def texture_region(root, path, fallback, copy):
    if path is None:
        return fallback
    if not path.is_file():
        raise ValueError(f"Texture file is missing: {path}")
    if copy:
        parents = [
            parent.name for parent in list(path.parents)[:PRESERVE_PARENT_DIRS]
            if parent.name and not parent.name.lower().endswith(".oca")
        ]
        destination = root.joinpath("textures", *reversed(parents), path.name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.resolve() != path:
            if destination.exists() and destination.read_bytes() != path.read_bytes():
                raise ValueError(f"Texture export would overwrite a different file: {destination}")
            if not destination.exists():
                shutil.copy2(path, destination)
        path = destination
    return Path(os.path.relpath(path, root)).with_suffix("").as_posix()


def sequence_exposures(scene, meshes, start, end, fps):
    """Sample Blender's image-user timing and compress it into drawing changes."""
    sequence_objects = {}
    for obj in meshes:
        node = object_texture(obj)
        if node is None or node.image.source != 'SEQUENCE':
            continue
        path = image_path(node.image)
        suffix = re.fullmatch(r"(.*?)(\d+)", path.stem) if path else None
        if suffix is None:
            raise ValueError(f"{obj.name}: image sequence needs a numbered filename.")
        sequence_objects[obj.name] = (obj, node, path, suffix[1], suffix[2])

    if not sequence_objects:
        return {}
    saved_frame, saved_subframe = scene.frame_current, scene.frame_subframe
    exposures = {name: [] for name in sequence_objects}
    try:
        for frame in range(start, end + 1):
            scene.frame_set(frame)
            depsgraph = bpy.context.evaluated_depsgraph_get()
            for name, (obj, node, path, prefix, digits) in sequence_objects.items():
                evaluated = obj.evaluated_get(depsgraph)
                user = node.id_data.evaluated_get(depsgraph).nodes[node.name].image_user
                elapsed = frame - user.frame_start
                duration = max(1, user.frame_duration)
                if evaluated.hide_render or elapsed < 0:
                    state = (None, None)
                else:
                    index = elapsed % duration if user.use_cyclic else min(elapsed, duration - 1)
                    number = int(digits) + index + user.frame_offset
                    drawing = path.with_name(f"{prefix}{number:0{len(digits)}d}{path.suffix}")
                    state = (drawing, evaluated.matrix_world.copy())
                keys = exposures[name]
                if not keys or state != keys[-1][1:]:
                    keys.append((frame_seconds(frame, start, fps), *state))
        for keys in exposures.values():
            end_time = frame_seconds(end, start, fps)
            if keys[-1][0] < end_time:
                keys.append((end_time, *keys[-1][1:]))
    finally:
        scene.frame_set(saved_frame, subframe=saved_subframe)
    return exposures

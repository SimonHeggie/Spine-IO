import filecmp
import os
import re
import shutil
import tempfile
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


def _copy_texture(source, destination):
    if destination.resolve() == source:
        return
    if destination.exists():
        if not filecmp.cmp(source, destination, shallow=False):
            raise ValueError(f"Texture export would overwrite a different file: {destination}")
    else:
        shutil.copy2(source, destination)


def _convert_exr(path, destination, scene, source_image):
    """Write a display PNG using the project's view transform and straight alpha."""
    image = bpy.data.images.load(str(path), check_existing=False)
    conversion = None
    try:
        if source_image is not None:
            image.colorspace_settings.name = source_image.colorspace_settings.name
            image.alpha_mode = source_image.alpha_mode
        conversion = bpy.data.scenes.new("Spine IO texture conversion")
        conversion.display_settings.display_device = scene.display_settings.display_device
        for setting in ("view_transform", "look", "exposure", "gamma"):
            setattr(conversion.view_settings, setting, getattr(scene.view_settings, setting))
        image_format = conversion.render.image_settings
        image_format.file_format = 'PNG'
        image_format.color_mode = 'RGBA'
        image_format.color_depth = '8'
        conversion.render.dither_intensity = 0
        with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
            png = Path(staging) / destination.name
            image.save_render(str(png), scene=conversion)
            _copy_texture(png, destination)
    finally:
        if conversion is not None:
            bpy.data.scenes.remove(conversion)
        bpy.data.images.remove(image)


def collection_folders(view_layer):
    """Return the first collection path for each object in this view layer."""
    folders = {}

    def visit(layer, parents):
        if layer.exclude:
            return
        for obj in layer.collection.objects:
            folders.setdefault(obj.name, parents)
        for child in layer.children:
            visit(child, (*parents, child.name))

    visit(view_layer.layer_collection, ())
    return folders


def _texture_folders(path, source_dir, collections, ignore_name):
    ignored = ignore_name.strip().casefold()
    if collections is not None:
        parts = collections
    elif path.parent.is_relative_to(source_dir):
        parts = path.parent.relative_to(source_dir).parts
    else:
        # External assets have no blend-relative tree. Use their named container
        # when available, otherwise keep the nearest source directories.
        parents = path.parent.parts
        match = next((i for i in range(len(parents) - 1, -1, -1)
                      if ignored and parents[i].casefold() == ignored), None)
        parts = parents[match + 1:] if match is not None else parents[-PRESERVE_PARENT_DIRS:]

    folders = []
    for name in parts:
        if name.casefold() == ignored or name.lower().endswith(".oca"):
            continue
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(" .")
        folders.append(safe or "_")
    return folders


def texture_region(root, path, fallback, copy, *, scene, source_image=None,
                   source_dir, collections=None, ignore_name="textures"):
    if path is None:
        return fallback
    if not path.is_file():
        raise ValueError(f"Texture file is missing: {path}")
    convert = path.suffix.lower() == ".exr"
    if copy or convert:
        folders = _texture_folders(path, source_dir, collections, ignore_name)
        destination = root.joinpath("textures", *folders, path.name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if convert:
            destination = destination.with_suffix(".png")
            _convert_exr(path, destination, scene, source_image)
        else:
            _copy_texture(path, destination)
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

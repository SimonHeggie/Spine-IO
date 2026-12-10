"""Run with blender -b --factory-startup --python-exit-code 1 --python tests/blender_export.py."""

import json
import math
import sys
import tempfile
from pathlib import Path

import addon_utils
import bpy
from mathutils import Quaternion


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
addon_utils.enable("spine_io")

from spine_io.Output.SPINE_Output_animation import action_curves  # noqa: E402
from spine_io.Output.SPINE_Output_formats import export_path  # noqa: E402


def bone_rig(name):
    arm = bpy.data.objects.new(name, bpy.data.armatures.new(name))
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    bone = arm.data.edit_bones.new('Root "A"')
    bone.head = (0, 0, 0)
    bone.tail = (0, 0, 1)
    child = arm.data.edit_bones.new("Quaternion bone")
    child.head = (0, 0, 1)
    child.tail = (0, 0, 2)
    child.parent = bone
    bpy.ops.object.mode_set(mode='OBJECT')
    return arm, arm.pose.bones[0]


def key_rotation(bone, last_angle):
    bone.rotation_mode = 'XYZ'
    for frame, angle in ((1, 0), (9, last_angle)):
        bone.rotation_euler.z = math.radians(angle)
        bone.keyframe_insert(data_path="rotation_euler", index=2, frame=frame)


def create_sprites(folder, arm):
    texture_dir = folder / "drawings.oca" / "Cels"
    texture_dir.mkdir(parents=True)
    for index in (1, 2):
        image = bpy.data.images.new(f"Drawing {index}", 16, 16, alpha=True)
        image.generated_color = (index / 2, 0, 0, 1)
        image.file_format = 'PNG'
        image.filepath_raw = str(texture_dir / f"Drawing_{index:04d}.png")
        image.save()
        bpy.data.images.remove(image)
    bpy.ops.mesh.primitive_plane_add(rotation=(math.pi / 2, 0, 0))
    mesh = bpy.context.object
    mesh.name = "Cel"
    mesh.parent = arm
    group = mesh.vertex_groups.new(name=arm.pose.bones[0].name)
    group.add(range(4), 1.0, 'REPLACE')
    mod = mesh.modifiers.new("Armature", 'ARMATURE')
    mod.object = arm
    mat = bpy.data.materials.new("Cel material")
    if mat.node_tree is None:
        mat.use_nodes = True
    mesh.data.materials.append(mat)
    texture = mat.node_tree.nodes.new('ShaderNodeTexImage')
    image = bpy.data.images.load(str(texture_dir / "Drawing_0001.png"))
    image.source = 'SEQUENCE'
    texture.image = image
    mat.node_tree.links.new(texture.outputs["Color"],
                            mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"])
    user = texture.image_user
    user.frame_start = 1
    user.frame_duration = 1
    user.use_auto_refresh = True
    for frame, offset in ((1, 0), (3, 1), (7, 0)):
        user.frame_offset = offset
        user.keyframe_insert(data_path="frame_offset", frame=frame)
    for frame, hidden in ((1, False), (5, True), (7, False)):
        mesh.hide_render = hidden
        mesh.keyframe_insert(data_path="hide_render", frame=frame)
    for frame, x in ((1, 0), (3, 0.5), (7, 0)):
        mesh.location.x = x
        mesh.keyframe_insert(data_path="location", index=0, frame=frame)
    for owner in (mat.node_tree, mesh):
        for curve in action_curves(owner):
            for key in curve.keyframe_points:
                key.interpolation = 'CONSTANT'
    for mode in ('NORMAL', 'ADD', 'MULTIPLY', 'LUMINOSITY'):
        mat.blend_mode = mode
        assert mat.blend_mode == mode
        assert mat.surface_render_method == 'BLENDED'
    mat.blend_mode = 'NONE'
    assert mat.blend_mode == 'NONE'
    assert mat.surface_render_method == 'DITHERED'
    mat.blend_mode = 'ADD'


def run(folder):
    folder.mkdir(parents=True, exist_ok=True)
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 9
    scene.render.fps = 24
    scene.render.fps_base = 1.001

    decoy, decoy_bone = bone_rig("Decoy")
    key_rotation(decoy_bone, 170)
    arm, bone = bone_rig("Armature")
    action = decoy.animation_data.action
    action.name = "Shared action"
    arm.animation_data_create().action = action
    arm.animation_data.action_slot = action.slots.new('OBJECT', arm.name)
    key_rotation(bone, 60)
    for frame, x in ((1, 0), (9, 2)):
        bone.location.y = x
        bone.keyframe_insert(data_path="location", index=1, frame=frame)
    child = arm.pose.bones["Quaternion bone"]
    for frame, angle in ((1, 0), (9, 45)):
        child.rotation_quaternion = Quaternion((0, 0, 1), math.radians(angle))
        child.keyframe_insert(data_path="rotation_quaternion", frame=frame)
    for curve in action_curves(arm):
        for key in curve.keyframe_points:
            key.interpolation = 'BEZIER'
    assert len(action.slots) == 2

    create_sprites(folder, arm)
    bpy.context.view_layer.objects.active = arm
    scene.frame_set(4, subframe=0.25)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "rig.blend"))
    for profile in ("SPINE_43", "SPINE_42", "SPINE_38", "DRAGONBONES_55"):
        requested = folder / f"{profile}.json"
        assert bpy.ops.spine_io.export_spine_json(filepath=str(requested), export_format=profile,
                                                 export_textures=True) == {'FINISHED'}
        assert (scene.frame_current, scene.frame_subframe) == (4, 0.25)
        doc = json.loads(export_path(requested, profile).read_text())
        if profile == "DRAGONBONES_55":
            assert doc["version"] == "5.5"
            armature = doc["armature"][0]
            assert armature["slot"][0]["blendMode"] == "screen"
            displays = armature["skin"][0]["slot"][0]["display"]
            assert displays[0]["weights"]
            for display in displays:
                assert display["path"].startswith("textures/")
                assert (folder / f'{display["path"]}.png').is_file()
            animation = armature["animation"][0]
            assert [key["value"] for key in animation["slot"][0]["displayFrame"]] == [0, 1, -1, 0, 0]
            assert math.isclose(animation["bone"][0]["rotateFrame"][-1]["rotate"], -60, abs_tol=1e-5)
            continue
        assert doc["skeleton"]["spine"].startswith({"SPINE_43": "4.3.", "SPINE_42": "4.2.",
                                                   "SPINE_38": "3.8."}[profile])
        assert doc["slots"][0]["blend"] == "screen"
        attachments = doc["skins"][0]["attachments"]["Cel"]
        assert len(attachments) == 2
        first, second = attachments.values()
        assert first["vertices"] != second["vertices"]
        assert len(first["vertices"]) > len(first["uvs"])
        for mesh in attachments.values():
            assert doc["skeleton"]["images"] == "./textures/"
            assert mesh["path"].startswith("Cels/")
            assert (folder / doc["skeleton"]["images"] / f'{mesh["path"]}.png').is_file()
        anim = doc["animations"]["Shared action"]
        keys = anim["slots"]["Cel"]["attachment"]
        assert [key["name"] for key in keys] == ["Cel_0001", "Cel_0002", None, "Cel_0001", "Cel_0001"]
        assert math.isclose(keys[1]["time"], 2 / (24 / 1.001), abs_tol=1e-7)
        timeline = anim["bones"][bone.name]
        field = "angle" if profile == "SPINE_38" else "value"
        assert len(timeline["rotate"]) == 2
        for key, angle in zip(timeline["rotate"], (0, 60)):
            assert math.isclose(key[field], angle, abs_tol=1e-5)
        assert "curve" in timeline["rotate"][0]
        quaternion_keys = anim["bones"]["Quaternion bone"]["rotate"]
        assert math.isclose(quaternion_keys[-1][field], 45, abs_tol=1e-5)
        assert attachments["Cel_0001"]["width"] == 16
        translation = "translate" if profile == "SPINE_38" else "translatex"
        assert translation in timeline
    print(f"Verified four export profiles on Blender {bpy.app.version_string}")


if "--" in sys.argv:
    run(Path(sys.argv[sys.argv.index("--") + 1]).resolve())
else:
    with tempfile.TemporaryDirectory(prefix="spine-io-") as path:
        run(Path(path))

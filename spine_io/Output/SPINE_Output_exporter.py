# SPINE_Output_exporter.py
# Thin exporter: bones/slots/weights/IO/logging only.
# Mesh, UV, tris, hull, edge logic → SPINE_Output_meshutils.
# Weight detection + influence building → SPINE_Output_weights.

import bpy, os, json, math, traceback
from pathlib import Path
from mathutils import Vector

from .SPINE_Output_config import (
    RIG_SCALE_MODE, RIG_SCALE_CONSTANT,
    ROOT_ROTATION_DEG, VERTICAL_TOL_DEG, WEIGHT_EPS, MAX_INFLUENCES,
    MESH_ROTATE_DEG_DEFAULT, MESH_ROTATE_DEG_BY_OBJECT,
    EMIT_NONESSENTIAL, EDGES_MODE, COPY_IF_MISSING
)

from .SPINE_Output_rigspace import (
    active_armature, armature_for_mesh, artwork_frame, frame_matrices, head_tail_in_frame,
    angle_ccw_xz, basis_from_parent, project_to_basis_px, compute_auto_rig_scale
)

from .SPINE_Output_helpers import normalize_deg, is_vertical_rel_deg, rotate2d

from .SPINE_Output_images_uv import (
    collection_folders, first_image_and_uvmap_for_obj, object_texture,
    sequence_exposures, texture_region, texture_size
)

from .SPINE_Output_meshutils import (
    prepare_region, build_edges_from_tris_and_manual, sanitize_vert_edges,
    encode_spine_edges, validate_attachment_edges, edges_perimeter_from_hull
)

from .SPINE_Output_weights import (
    mesh_has_deform_weights, pick_slot_bone_for_object, build_vertex_influences,
    first_nonroot_deform_child
)

from ..Edit.BLENDER_Edit_BLEND_MODE import detect_material_blend_mode, SPINE_BLEND
from .SPINE_Output_animation import action_curves, build_animations
from .SPINE_Output_formats import DEFAULT_FORMAT, export_path, serialize


def export_now(out_json_path=None, copy_textures=None, profile=DEFAULT_FORMAT, *,
               texture_layout="SOURCE", ignore_texture_folders=True, texture_folder_name="textures"):
    """Export a rig or flat mesh artwork to the selected JSON format."""

    # Resolve the .blend path (used only for the legacy no-arg mode)
    blend_path = Path(bpy.data.filepath) if bpy.data.filepath else Path(os.getcwd()) / "untitled.blend"

    destination = out_json_path or blend_path.with_suffix(".json")
    out_json = export_path(destination, profile)
    base_dir, base_name = out_json.parent, out_json.stem

    base_dir.mkdir(parents=True, exist_ok=True)
    out_log = base_dir / f"{base_name}_log.txt"

    LOG = []

    def log(m):
        s = str(m)
        print(s)
        LOG.append(s)

    # Decide texture copy behaviour
    do_copy_textures = COPY_IF_MISSING if copy_textures is None else bool(copy_textures)
    texture_root = base_dir.resolve()
    source_dir = blend_path.parent.resolve()
    ignore_name = texture_folder_name if ignore_texture_folders else ""
    collections = collection_folders(bpy.context.view_layer) if texture_layout == "COLLECTION" else {}

    log(f"=== {profile} Export Start ===")
    log(f"Blend: {blend_path}")
    log(f"JSON out: {out_json}")
    log(f"Base dir: {base_dir}")
    log(f"Copy textures: {do_copy_textures}")
    log(f"Texture folders: {texture_layout}")
    if ignore_name.strip():
        log(f"Ignored texture folder: {ignore_name.strip()}")

    scene = bpy.context.scene
    exposures = {}
    try:
        arm = active_armature()
        if arm is None:
            meshes = [obj for obj in bpy.context.view_layer.objects
                      if obj.type == 'MESH' and obj.data.polygons]
            if not meshes:
                raise RuntimeError("No mesh artwork found in the active view layer.")
            toFrame = artwork_frame(scene, meshes)
            log(f"[SpineExport] Adding a root bone for {len(meshes)} unrigged meshes.")
            grease_pencil_count = sum(obj.type == 'GREASEPENCIL' for obj in scene.objects)
            if grease_pencil_count:
                log(f"[SpineExport] Skipping {grease_pencil_count} Grease Pencil objects. "
                    "Export uses mesh artwork.")
        else:
            # Keep meshes belonging to other rigs out of the active rig export.
            meshes = [obj for obj in scene.objects
                      if obj.type == 'MESH' and armature_for_mesh(obj) == arm]
            if not meshes:
                raise RuntimeError("No meshes linked to active armature.")
            if not arm.data.bones:
                raise RuntimeError("The active armature has no bones.")
            toFrame, _ = frame_matrices(arm)

        meshes.sort(key=lambda obj: ((toFrame @ obj.matrix_world.translation).y
                                    if arm is None else obj.matrix_world.translation.y,
                                    obj.name), reverse=True)

        # Rig scale in px/BU
        if RIG_SCALE_MODE.upper() == "CONSTANT":
            SCALE = float(RIG_SCALE_CONSTANT)
        else:
            SCALE = compute_auto_rig_scale(meshes, toFrame)
        log(f"[SpineExport] Rig scale = {SCALE:.4f} px/BU")

        all_bones = list(arm.data.bones) if arm is not None else []

        # ----------------------------------------------------------------------------
        # Bones
        # ----------------------------------------------------------------------------
        bones_out = []
        headF = {}
        tailF = {}
        angleF = {}

        for b in all_bones:
            hF, tF = head_tail_in_frame(b, arm, toFrame)
            headF[b.name] = hF
            tailF[b.name] = tF
            angleF[b.name] = angle_ccw_xz(hF, tF)

        for b in all_bones:
            hF = headF[b.name]
            tF = tailF[b.name]

            dx = (tF.x - hF.x)
            dz = (tF.z - hF.z)
            length_bu = math.hypot(dx, dz)
            length_px = max(0.01, length_bu * SCALE)

            if b.parent is None:
                bones_out.append({
                    "name": b.name,
                    "length": round(length_px, 4),
                    "rotation": float(f"{ROOT_ROTATION_DEG:.4f}")
                })
            else:
                p = b.parent
                bx, by = basis_from_parent(headF[p.name], tailF[p.name])
                x_px, y_px = project_to_basis_px(headF[p.name], bx, by, headF[b.name], SCALE)

                rel_ccw = angleF[b.name] - angleF[p.name]
                rot_spine = normalize_deg(-rel_ccw)
                if not is_vertical_rel_deg(rel_ccw, VERTICAL_TOL_DEG):
                    rot_spine = -rot_spine

                d = {"name": b.name, "parent": p.name, "length": round(length_px, 4)}
                if abs(x_px) > 1e-6:
                    d["x"] = round(x_px, 4)
                if abs(y_px) > 1e-6:
                    d["y"] = round(y_px, 4)
                if abs(rot_spine) > 1e-6:
                    d["rotation"] = round(rot_spine, 4)
                bones_out.append(d)

        if arm is None:
            root_bone_name = "root"
            bones_out.append({"name": root_bone_name, "length": 0})
            headF[root_bone_name] = Vector((0, 0, 0))
            tailF[root_bone_name] = Vector((1, 0, 0))
        else:
            root_bone_name = next(bone.name for bone in all_bones if bone.parent is None)

        bone_to_skel_idx = {bone["name"]: index for index, bone in enumerate(bones_out)}
        deform_names = {bone.name for bone in all_bones if bone.use_deform}

        fps = scene.render.fps / scene.render.fps_base
        key_frames = [point.co.x for curve in (action_curves(arm) if arm is not None else ())
                      for points in (curve.keyframe_points, curve.sampled_points)
                      for point in points]
        start = min([scene.frame_start, *key_frames])
        exposures = sequence_exposures(scene, meshes, math.floor(start), scene.frame_end, fps)
        if exposures:
            start = math.floor(start)
        slots_out = []
        skin_atts = {}
        slot_timelines = {}

        # ============== attachments ==============
        for o in meshes:
            weighted_flag = mesh_has_deform_weights(o, deform_names, WEIGHT_EPS)
            if arm is None or o.vertex_groups:
                slot_bone = root_bone_name
            else:
                slot_bone = pick_slot_bone_for_object(
                    o, arm, bone_to_skel_idx, all_bones, deform_names
                )

            slot_name = o.name

            # Detect Spine blend mode from BLEND-MODE node (if present)
            material = o.material_slots[0].material if o.material_slots else None
            material_mode = detect_material_blend_mode(material) if material else 'NONE'
            blend_mode = SPINE_BLEND.get(material_mode)
            if material_mode == 'UNSUPPORTED':
                log(f"[BlendDetect] {slot_name}: target does not support Hard Light. Using Normal.")

            slot_dict = {"name": slot_name, "bone": slot_bone, "attachment": slot_name}
            if blend_mode:
                slot_dict["blend"] = blend_mode
                log(f"[BlendDetect] Slot '{slot_name}' → blend='{blend_mode}'")
            else:
                log(f"[BlendDetect] Slot '{slot_name}' → default blend (normal)")

            slots_out.append(slot_dict)

            me = o.data
            if not me.polygons:
                raise ValueError(f"{slot_name}: export requires at least one mesh face.")
            me.calc_loop_triangles()

            info = first_image_and_uvmap_for_obj(o)
            stem, src_path, uvmap_name, size = info or (slot_name, None, None, None)
            img_w, img_h = size or (100, 100)
            drawings = exposures.get(slot_name)
            texture = object_texture(o)
            image = texture.image if texture else None
            def region_for(path):
                return texture_region(texture_root, path, stem, do_copy_textures,
                                      scene=scene, source_image=image, source_dir=source_dir,
                                      collections=collections.get(slot_name), ignore_name=ignore_name)

            region_path = region_for(src_path) if not drawings else None

            # ---------------- UV layer ----------------
            if uvmap_name and uvmap_name in me.uv_layers:
                uv_layer = me.uv_layers[uvmap_name]
            else:
                uv_layer = me.uv_layers.active

            projected_xy = None
            if arm is None:
                transform = toFrame @ o.matrix_world
                points = [transform @ vertex.co for vertex in me.vertices]
                projected_xy = [(point.x * SCALE, point.z * SCALE) for point in points]
            rot_deg = MESH_ROTATE_DEG_BY_OBJECT.get(o.name, MESH_ROTATE_DEG_DEFAULT)
            region_xy, uvs, new_to_src, triangles, hull_idx = prepare_region(
                me=me,
                uv_layer=uv_layer,
                img_w=img_w,
                img_h=img_h,
                rotate_fn=rotate2d,
                rotate_deg=(rot_deg or 0.0),
                projected_xy=projected_xy,
            )

            # Attachment center (slot placement)
            vsum = Vector((0.0, 0.0, 0.0))
            cnt = 0
            for v in me.vertices:
                vsum += o.matrix_world @ v.co
                cnt += 1
            center_world = (vsum / cnt) if cnt > 0 else (o.matrix_world @ Vector((0.0, 0.0, 0.0)))
            center_frame = (toFrame @ center_world.to_4d()).xyz

            # Slot basis for projection
            bx_slot, by_slot = basis_from_parent(headF[slot_bone], tailF[slot_bone])
            att_lx_slot, att_ly_slot = project_to_basis_px(
                headF[slot_bone], bx_slot, by_slot, center_frame, SCALE
            )

            # Weight fallback bone
            fb = first_nonroot_deform_child(all_bones, deform_names) or slot_bone

            vgroups_for_vert = build_vertex_influences(
                obj=o, deform_names=deform_names, weight_eps=WEIGHT_EPS,
                max_influences=MAX_INFLUENCES, fallback_bone=fb,
            ) if weighted_flag else {}
            bone_bases = {name: basis_from_parent(headF[name], tailF[name]) for name in deform_names}
            bone_bases[slot_bone] = (bx_slot, by_slot)

            def encode_vertices(drawing_matrix=None):
                vertices = []
                for index, (source_index, _) in enumerate(new_to_src):
                    if drawing_matrix is not None:
                        point = toFrame @ drawing_matrix @ me.vertices[source_index].co
                        lx, ly = project_to_basis_px(headF[slot_bone], bx_slot, by_slot, point, SCALE)
                    elif projected_xy is not None:
                        lx, ly = projected_xy[source_index]
                    else:
                        x, y = region_xy[index]
                        lx, ly = x + att_lx_slot, y + att_ly_slot
                    if not weighted_flag:
                        vertices.extend((round(lx, 4), round(ly, 4)))
                        continue
                    pF = Vector((
                        headF[slot_bone].x + (bx_slot[0] * lx + by_slot[0] * ly) / SCALE,
                        0.0,
                        headF[slot_bone].z + (bx_slot[1] * lx + by_slot[1] * ly) / SCALE,
                    ))
                    influences = vgroups_for_vert.get(source_index) or [(fb, 1.0)]
                    vertices.append(len(influences))
                    for name, weight in influences:
                        bx, by = bone_bases[name]
                        x, y = project_to_basis_px(headF[name], bx, by, pF, SCALE)
                        vertices.extend((bone_to_skel_idx[name], round(x, 4), round(y, 4), round(weight, 6)))
                return vertices

            # ---------------- Attachment block ----------------
            att = {
                "type": "mesh",
                "name": slot_name,
                "path": region_path,
                "x": 0, "y": 0,
                "uvs": uvs,  # uvs from prepare_region (already flat [u,v,...])
                "triangles": [int(t) for t in triangles],
                "vertices": encode_vertices(),
                "width": img_w, "height": img_h
            }

            # ---- Edges (export all mesh edges → preserve quads/n-gons visually)
            edges_for_spine = []
            if EMIT_NONESSENTIAL and EDGES_MODE != "off":
                raw_edges_vert = build_edges_from_tris_and_manual(
                    triangles=triangles,
                    new_to_src=new_to_src,
                    region_xy=region_xy,
                    me_edges=me.edges,
                    mode="all",             # take every Blender edge in NEW vertex space
                    use_seams=True,         # harmless in "all"
                    use_sharp=True,         # harmless in "all"
                    include_boundary=False  # avoid duplicating boundary from tris
                )

                vertex_count = len(region_xy)
                clean_vert = sanitize_vert_edges(raw_edges_vert, vertex_count)

                # Fallback: perimeter from hull if nothing survived
                if not clean_vert and hull_idx and len(hull_idx) >= 3:
                    clean_vert = edges_perimeter_from_hull(hull_idx)

                if clean_vert:
                    # Encode to even indices into [x,y,...] stream (Spine requirement)
                    edges_for_spine = encode_spine_edges(
                        keep_edges_new=clean_vert,
                        vertex_count=vertex_count
                    )

                # Attach nonessential data
                att["hull"] = int(max(3, len(hull_idx))) if hull_idx else int(len(region_xy))
                if edges_for_spine and (len(edges_for_spine) % 2 == 0):
                    att["edges"] = edges_for_spine

            # Validate edges formatting
            try:
                validate_attachment_edges(att)
                log(
                    f"[OK] {slot_name}: weighted={weighted_flag} "
                    f"v={len(uvs)//2} vertsLen={len(att['vertices'])} "
                    f"edgesLen={len(att.get('edges', []))}"
                )
            except RuntimeError as ve:
                log(f"[EdgeValidation][ERROR] '{slot_name}': {ve}")

            if drawings:
                attachments = skin_atts.setdefault(slot_name, {})
                keys = []
                names = {}
                drawing_assets = {}
                for time, path, matrix in drawings:
                    attachment = None
                    if path is not None:
                        key = (path, tuple(tuple(row) for row in matrix))
                        attachment = names.get(key)
                        if attachment is None:
                            attachment = f"{slot_name}_{len(names) + 1:04d}"
                            names[key] = attachment
                            if path not in drawing_assets:
                                drawing_assets[path] = (region_for(path), *texture_size(path))
                            region, width, height = drawing_assets[path]
                            attachments[attachment] = {
                                **att, "name": attachment, "vertices": encode_vertices(matrix),
                                "path": region, "width": width, "height": height,
                            }
                    keys.append({"time": time, "name": attachment})
                slot_dict["attachment"] = keys[0]["name"]
                if slot_dict["attachment"] is None:
                    del slot_dict["attachment"]
                slot_timelines[slot_name] = {"attachment": keys}
            else:
                skin_atts.setdefault(slot_name, {})[slot_name] = att

        animations_out = build_animations(
            arm, SCALE, start, fps, legacy=profile in {"SPINE_38", "DRAGONBONES_55"}
        ) if arm is not None else {}
        if slot_timelines:
            data = arm.animation_data if arm is not None else None
            name = data.action.name if data and data.action else scene.name
            animations_out.setdefault(name, {})["slots"] = slot_timelines

        bounds = {"x": 0, "y": 0, "width": 0, "height": 0}
        if arm is None:
            points = [attachment["vertices"] for slot in skin_atts.values()
                      for attachment in slot.values()]
            if points:
                left = min(min(vertices[::2]) for vertices in points)
                bottom = min(min(vertices[1::2]) for vertices in points)
                right = max(max(vertices[::2]) for vertices in points)
                top = max(max(vertices[1::2]) for vertices in points)
                bounds = {"x": left, "y": bottom, "width": round(right - left, 4),
                          "height": round(top - bottom, 4)}

        images_root = "./"
        if profile != "DRAGONBONES_55":
            attachments = [attachment for slot in skin_atts.values() for attachment in slot.values()]
            if attachments and all(attachment["path"].startswith("textures/") for attachment in attachments):
                images_root = "./textures/"
                for attachment in attachments:
                    attachment["path"] = attachment["path"].removeprefix("textures/")

        log(f"[SpineExport] Images folder relative to JSON: {images_root}")

        spine_doc = {
            "skeleton": {
                "hash": "",
                **bounds,
                "fps": fps,
                "images": images_root
            },
            "bones": bones_out,
            "slots": slots_out,
            "skins": [
                {
                    "name": "default",
                    "attachments": skin_atts
                }
            ],
            "animations": animations_out
        }

        out_json.write_text(
            json.dumps(serialize(spine_doc, profile, base_name.removesuffix("_ske"), fps),
                       ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        log(f"[SpineExport] Wrote: {out_json}")

    except Exception as ex:
        tb = traceback.format_exc()
        log("[FATAL] " + str(ex))
        log(tb)
        out_log.write_text("\n".join(LOG), encoding="utf-8")
        raise
    finally:
        if exposures and not bpy.app.background:
            # Restoring via frame_set evaluates the scene but only redraws windows.
            # Reassign the same subframe to also queue Blender's timeline refresh.
            scene.frame_subframe = scene.frame_subframe

    out_log.write_text("\n".join(LOG), encoding="utf-8")
    print(f"[SpineExport] Log written: {out_log}")
    return str(out_json)


__all__ = ["export_now"]

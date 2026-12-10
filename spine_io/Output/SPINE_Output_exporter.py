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
    active_armature, armature_for_mesh, frame_matrices, head_tail_in_frame,
    angle_ccw_xz, basis_from_parent, project_to_basis_px, compute_auto_rig_scale
)

from .SPINE_Output_helpers import normalize_deg, is_vertical_rel_deg, rotate2d

from .SPINE_Output_images_uv import (
    first_image_and_uvmap_for_obj, texture_region, texture_size, sequence_exposures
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


def export_now(out_json_path=None, copy_textures=None, profile=DEFAULT_FORMAT):
    """Export the active rig and its bound meshes to the selected JSON format."""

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

    log(f"=== {profile} Export Start ===")
    log(f"Blend: {blend_path}")
    log(f"JSON out: {out_json}")
    log(f"Base dir: {base_dir}")
    log(f"Copy textures: {do_copy_textures}")

    try:
        arm = active_armature()
        if not arm:
            raise RuntimeError("No armature found.")

        # armature_for_mesh keeps multiple rigs sane: only meshes bound to this arm
        meshes = [
            o for o in bpy.context.scene.objects
            if o.type == 'MESH' and armature_for_mesh(o) == arm
        ]
        if not meshes:
            raise RuntimeError("No meshes linked to active armature.")

        # Depth order: front first
        meshes.sort(key=lambda o: (o.matrix_world.translation.y, o.name), reverse=True)

        toFrame, _ = frame_matrices(arm)

        # Rig scale in px/BU
        if RIG_SCALE_MODE.upper() == "CONSTANT":
            SCALE = float(RIG_SCALE_CONSTANT)
        else:
            SCALE = compute_auto_rig_scale(meshes, toFrame)
        log(f"[SpineExport] Rig scale = {SCALE:.4f} px/BU")

        # Frame matrices
        all_bones = list(arm.data.bones)
        if not all_bones:
            raise RuntimeError("The active armature has no bones.")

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

        # Find the skeleton root bone name (first bone without a parent)
        root_bone_name = None
        for b in all_bones:
            if b.parent is None:
                root_bone_name = b.name
                break
        if root_bone_name is None and bones_out:
            # Fallback: first bone entry if something is odd
            root_bone_name = bones_out[0]["name"]

        bone_to_skel_idx = {bones_out[i]["name"]: i for i in range(len(bones_out))}
        deform_bones = [b for b in all_bones if getattr(b, "use_deform", True)]
        deform_names = {b.name for b in deform_bones}

        scene = bpy.context.scene
        fps = scene.render.fps / scene.render.fps_base
        key_frames = [point.co.x for curve in action_curves(arm)
                      for points in (curve.keyframe_points, curve.sampled_points)
                      for point in points]
        start = min([scene.frame_start, *key_frames])
        exposures = sequence_exposures(scene, meshes, math.floor(start), scene.frame_end, fps)
        if exposures:
            start = math.floor(start)
        slots_out = []
        skin_atts = {}
        slot_timelines = {}
        drawing_assets = {}

        # ============== attachments ==============
        for o in meshes:
            # Mesh participates in the rig if it has ANY vertex groups.
            has_any_vgroups = bool(o.vertex_groups)

            # Weighted vs unweighted (for vertex encoding) still based on deform weights only.
            weighted_flag = mesh_has_deform_weights(o, deform_names, WEIGHT_EPS)

            # Candidate slot bone from helper
            slot_bone_candidate = pick_slot_bone_for_object(
                o, arm, bone_to_skel_idx, all_bones, deform_names
            )

            # POLICY: Any rigged mesh (has vertex groups) should attach its slot to
            # the root bone of THIS armature. Unrigged meshes (FX, BG, etc.) use
            # the heuristic slot bone.
            if has_any_vgroups and root_bone_name:
                slot_bone = root_bone_name
            else:
                slot_bone = slot_bone_candidate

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
            region_path = texture_region(base_dir.resolve(), src_path, stem, do_copy_textures) if not drawings else None

            # ---------------- UV layer ----------------
            if uvmap_name and uvmap_name in me.uv_layers:
                uv_layer = me.uv_layers[uvmap_name]
            else:
                uv_layer = me.uv_layers.active

            # ---- mesh prep (meshutils) → NEW logical space ----
            rot_deg = MESH_ROTATE_DEG_BY_OBJECT.get(o.name, MESH_ROTATE_DEG_DEFAULT)
            region_xy, uvs, new_to_src, triangles, hull_idx = prepare_region(
                me=me,
                uv_layer=uv_layer,
                img_w=img_w,
                img_h=img_h,
                rotate_fn=rotate2d,
                rotate_deg=(rot_deg or 0.0),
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
                for time, path, matrix in drawings:
                    attachment = None
                    if path is not None:
                        key = (path, tuple(tuple(row) for row in matrix))
                        attachment = names.get(key)
                        if attachment is None:
                            attachment = f"{slot_name}_{len(names) + 1:04d}"
                            names[key] = attachment
                            if path not in drawing_assets:
                                region = texture_region(base_dir.resolve(), path, stem, do_copy_textures)
                                drawing_assets[path] = (region, *texture_size(path))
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
        )
        if slot_timelines:
            data = arm.animation_data
            name = data.action.name if data and data.action else scene.name
            animations_out.setdefault(name, {})["slots"] = slot_timelines

        spine_doc = {
            "skeleton": {
                "hash": "",
                "x": 0,
                "y": 0,
                "width": 0,
                "height": 0,
                "fps": fps,
                "images": "./"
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

    out_log.write_text("\n".join(LOG), encoding="utf-8")
    print(f"[SpineExport] Log written: {out_log}")
    return str(out_json)


__all__ = ["export_now"]

# spine_io/__init__.py
# Add-on entry point for Spine IO

bl_info = {
    "name": "Spine IO",
    "author": "Simon Heggie",
    "version": (0, 0, 5),
    "blender": (4, 5, 0),
    "location": "File > Export > Spine / DragonBones (.json), 3D Viewport > Sidebar > Spine-IO",
    "description": "Export armatures, meshes, and animation to Spine or DragonBones JSON.",
    "category": "Import-Export",
}

import bpy
from bpy.types import Operator, AddonPreferences, Panel
from bpy.props import StringProperty, BoolProperty, EnumProperty
from pathlib import Path

from .Output import SPINE_Output_exporter
from .Output.SPINE_Output_formats import DEFAULT_FORMAT, EXPORT_FORMATS, export_path
from .Edit import BLENDER_Edit_BLEND_MODE


# ------------------------------------------------------------------------
# Add-on Preferences
# ------------------------------------------------------------------------

class BlenderSpineIO_Preferences(AddonPreferences):
    bl_idname = __package__

    last_export_path: StringProperty(
        name="Last Export Path",
        subtype='FILE_PATH',
        default="",
        description="Last used Spine JSON export path (file or directory)",
    )

    export_textures: BoolProperty(
        name="Export Textures",
        description="Copy textures into the export folder when exporting",
        default=False,
    )

    export_format: EnumProperty(name="Format", items=EXPORT_FORMATS, default=DEFAULT_FORMAT)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "export_format")
        layout.prop(self, "export_textures")


# ------------------------------------------------------------------------
# Export operator (file dialog version - File > Export)
# ------------------------------------------------------------------------

class BLENDER_SPINE_IO_OT_export_spine(Operator):
    """Export the active rig or flat mesh artwork using the selected JSON format"""
    bl_idname = "spine_io.export_spine_json"
    bl_label = "Export Spine / DragonBones JSON"
    bl_options = {'REGISTER'}

    filepath: StringProperty(
        name="File Path",
        description="File path for the exported skeleton JSON",
        subtype='FILE_PATH',
        default="",
    )

    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})
    check_existing: BoolProperty(default=True, options={'HIDDEN'})
    export_format: EnumProperty(name="Format", items=EXPORT_FORMATS, default=DEFAULT_FORMAT)
    export_textures: BoolProperty(name="Copy Textures", description="Copy textures beside the JSON")

    def draw(self, context):
        self.layout.prop(self, "export_format")
        self.layout.prop(self, "export_textures")

    def invoke(self, context, event):
        # Require saving before export
        if not bpy.data.filepath:
            self.report({'ERROR'}, "Please save your .blend file before exporting.")
            return {'CANCELLED'}

        addon = context.preferences.addons.get(__package__)
        prefs = getattr(addon, "preferences", None) if addon else None

        if prefs:
            if not self.properties.is_property_set("export_format"):
                self.export_format = prefs.export_format
            if not self.properties.is_property_set("export_textures"):
                self.export_textures = prefs.export_textures

        # Default = prefs path if present, otherwise beside the blend
        if prefs and prefs.last_export_path.strip():
            self.filepath = prefs.last_export_path
        else:
            blend_path = Path(bpy.data.filepath)
            self.filepath = str(blend_path.with_suffix(".json"))

        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if not self.filepath.strip():
            self.report({'ERROR'}, "No output file path specified.")
            return {'CANCELLED'}

        addon = context.preferences.addons.get(__package__)
        prefs = getattr(addon, "preferences", None) if addon else None

        profile = self.export_format
        out_path = export_path(bpy.path.abspath(self.filepath), profile)

        try:
            out_str = SPINE_Output_exporter.export_now(
                out_json_path=str(out_path),
                copy_textures=self.export_textures,
                profile=profile,
            )
        except Exception as ex:
            import traceback
            traceback.print_exc()
            self.report({'ERROR'}, f"Export failed: {ex}")
            return {'CANCELLED'}

        # Save for quick-export
        if prefs:
            prefs.last_export_path = str(out_path)
            prefs.export_format = profile
            prefs.export_textures = self.export_textures

        self.report({'INFO'}, f"Exported: {out_str}")
        return {'FINISHED'}


# ------------------------------------------------------------------------
# Quick export operator (no dialog - Sidebar)
# ------------------------------------------------------------------------

class BLENDER_SPINE_IO_OT_export_spine_quick(Operator):
    """Quick export using the path in Spine-IO panel / preferences"""
    bl_idname = "spine_io.export_spine_json_quick"
    bl_label = "Export JSON (Quick)"
    bl_options = {'REGISTER'}

    def execute(self, context):
        addon = context.preferences.addons.get(__package__)
        prefs = getattr(addon, "preferences", None) if addon else None

        # Require a saved .blend file
        if not bpy.data.filepath:
            self.report({'ERROR'}, "Please save your .blend file before exporting.")
            return {'CANCELLED'}

        blend_name = Path(bpy.data.filepath).stem

        # Determine quick export path
        if prefs and prefs.last_export_path:
            raw = prefs.last_export_path
            p = Path(raw)

            # Case 1 — user entered a trailing slash → treat as directory
            if raw.endswith("/") or raw.endswith("\\"):
                out_path = p / f"{blend_name}.json"

            # Case 2 — existing directory path
            elif p.exists() and p.is_dir():
                out_path = p / f"{blend_name}.json"

            # Case 3 — treated as file path
            else:
                out_path = p
                if out_path.suffix.lower() != ".json":
                    out_path = out_path.with_suffix(".json")
        else:
            # Case 4 — nothing saved yet → put beside .blend
            out_path = Path(bpy.data.filepath).with_suffix(".json")

        profile = prefs.export_format if prefs else DEFAULT_FORMAT
        out_path = export_path(out_path, profile)
        copy_tex = prefs.export_textures if prefs else False

        try:
            out_str = SPINE_Output_exporter.export_now(
                out_json_path=str(out_path),
                copy_textures=copy_tex,
                profile=profile,
            )
        except Exception as ex:
            import traceback
            traceback.print_exc()
            self.report({'ERROR'}, f"Quick export failed: {ex}")
            return {'CANCELLED'}

        # Save as new last export path
        if prefs:
            prefs.last_export_path = str(out_path)

        self.report({'INFO'}, f"Quick-exported: {out_str}")
        return {'FINISHED'}


# ------------------------------------------------------------------------
# File menu hook
# ------------------------------------------------------------------------

def menu_func_export(self, context):
    self.layout.operator(
        BLENDER_SPINE_IO_OT_export_spine.bl_idname,
        text="Spine / DragonBones (.json)",
    )


# ------------------------------------------------------------------------
# 3D Viewport panel
# ------------------------------------------------------------------------

class VIEW3D_PT_spine_io(Panel):
    bl_label = "Spine IO"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Spine-IO"

    def draw(self, context):
        layout = self.layout
        addon = context.preferences.addons.get(__package__)
        prefs = getattr(addon, "preferences", None) if addon else None

        # --- Export controls ---
        box = layout.box()
        box.label(text="Export JSON", icon='EXPORT')

        row = box.row()
        if prefs:
            row.prop(prefs, "last_export_path", text="")
        else:
            row.label(text="(no preferences)", icon='ERROR')

        row = box.row()
        row.operator(
            BLENDER_SPINE_IO_OT_export_spine_quick.bl_idname,
            text="Export",
        )

        if prefs:
            box.prop(prefs, "export_format")
            box.prop(prefs, "export_textures")

        # --- Blend-Mode Editor ---
        box = layout.box()
        header = box.row()
        header.label(text="Blend-Modes", icon='SHADING_RENDERED')
        sel = [o for o in context.selected_objects if o.type == 'MESH']
        if not sel:
            box.label(text="Select mesh objects to edit blend-modes.", icon='INFO')
            return

        for obj in sel:
            col = box.column(align=True)
            col.label(text=obj.name, icon='MESH_DATA')

            for slot in obj.material_slots:
                mat = slot.material
                row = col.row(align=True)

                if mat is None:
                    row.label(text=f"{slot.name}: (no material)", icon='ERROR')
                    continue

                row.label(text=mat.name, icon='MATERIAL')
                row.prop(mat, "blend_mode", text="")


# ------------------------------------------------------------------------
# Registration
# ------------------------------------------------------------------------

classes = (
    BlenderSpineIO_Preferences,
    BLENDER_SPINE_IO_OT_export_spine,
    BLENDER_SPINE_IO_OT_export_spine_quick,
    VIEW3D_PT_spine_io,
)


def register():
    from bpy.utils import register_class
    for cls in classes:
        register_class(cls)

    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)

    bpy.types.Material.blend_mode = EnumProperty(
        name="Blend Mode",
        description="Blend mode for layered image materials",
        items=BLENDER_Edit_BLEND_MODE.BLEND_MODE_ITEMS,
        get=BLENDER_Edit_BLEND_MODE.get_blend_mode,
        set=BLENDER_Edit_BLEND_MODE.set_blend_mode,
    )


def unregister():
    from bpy.utils import unregister_class

    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)

    if hasattr(bpy.types.Material, "blend_mode"):
        del bpy.types.Material.blend_mode

    for cls in reversed(classes):
        unregister_class(cls)


if __name__ == "__main__":
    register()

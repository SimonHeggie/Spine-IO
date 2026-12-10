# Spine IO

Spine IO exports Blender rigs and animation to Spine and DragonBones JSON. It requires Blender 4.5 LTS or later.

By Simon Heggie. [GPL-3.0-or-later](LICENSE). [Watch the original demo](https://odysee.com/@DigitalArtFreedom:6/EP-0001_Blender-Spine-IO_pre-release).

## Install and export

1. In Blender, open **Edit > Preferences > Get Extensions**. Choose **Install from Disk** and select the release ZIP.
2. Save your blend file and select the armature you want to export.
3. Open **File > Export > Spine / DragonBones (.json)** and choose the format you need.

The menu has Spine 4.3.39-beta, Spine 4.2 (`4.2.0`), Spine 3.8 (`3.8.99`), and DragonBones 5.5. Rigby2D can read the Spine 4.2, Spine 3.8, and DragonBones files. DragonBones 5.5 is the version COA Tools 2 exports.

Turn on **Copy Textures** to copy images into `textures/` next to the JSON. Otherwise the JSON points to the source files. DragonBones writes a `*_ske.json` file and uses loose images. Pack an atlas separately if your target needs one.

The **Spine-IO** tab in the 3D Viewport sidebar has Quick Export and the blend mode controls. Quick Export remembers the last path and format.

## Rigs and animation

Keep the rig's neutral root at the origin. The exporter uses the original 90-degree root rotation. It exports weighted and unweighted meshes with UVs, triangles, hulls, and internal edges. The default is four bone influences per vertex. For an unparented mesh, the armature modifier tells the exporter which rig to use.

Animation comes from the Action slot assigned to the armature. Export is limited to planar FK channels from one Action. Euler animation uses the configured rotation axis. Quaternion and axis-angle keys are sampled around that axis. Bake IK, constraints, or NLA animation to FK in Blender first. The exporter skips driven opacity.

## Images and blend modes

The exporter uses the mesh's first material slot. Image sequences need numbered files on disk. To hold a drawing on screen as in HandOff, set **Frames** to 1 on the image texture node and keyframe **Offset** whenever the drawing changes. Spine IO samples the scene's frame range and writes attachment changes, including keyed visibility and crop placement.

The blend modes are Normal, Screen, Additive, and Multiply. Existing Spine IO blend nodes keep their original mapping. A HandOff material using Hard Light exports as Normal. The export log records the change.

## Tests and builds

Run the exporter test from the repository root.

```sh
blender -b --factory-startup --python-exit-code 1 --python tests/blender_export.py
blender --command extension build --source-dir spine_io --output-dir dist
```

## Plans

Clean up the root transform, support control bones, and export IK, constraints, and driver animation. Other planned work includes exporting multiple Actions, skin swaps, slot colours and two-colour tint, and naming slots from PSD or Krita layers.

Importing, tools for scenes with multiple rigs, and export presets for Godot, Armory, and Unity are longer-term plans.

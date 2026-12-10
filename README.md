# Spine-IO

Spine IO exports Blender rigs and animation to Spine and DragonBones JSON. Version 0.0.9 requires Blender 4.5 LTS or later. I called it Spine-IO because I'd like to add importing later.

By Simon Heggie. [GPL-3.0-or-later](LICENSE).

[![Spine-IO pre-release demo](https://img.youtube.com/vi/62W1ierof6g/maxresdefault.jpg)](https://odysee.com/@DigitalArtFreedom:6/EP-0001_Blender-Spine-IO_pre-release)

## Install and export

For the older build that works with Blender 4.2, see [Spine IO on Blender Extensions](https://extensions.blender.org/add-ons/spine-io/versions/).

1. In Blender, open **Edit > Preferences > Get Extensions**. Choose **Install from Disk** and select the release ZIP.
2. Save your blend file. If the character has a rig, select its armature.
3. Open **File > Export > Spine / DragonBones (.json)** and choose the format you need.

| Export option | JSON version | Use it with |
| --- | --- | --- |
| Spine 4.3.39-beta | `4.3.39-beta` | Spine 4.3 beta, the original Spine-IO format |
| Spine 4.2 | `4.2.0` | Spine 4.2 or Rigby2D |
| Spine 3.8 | `3.8.99` | Spine 3.8 or Rigby2D |
| DragonBones 5.5 | `5.5` | Rigby2D or a pipeline using the COA Tools 2 data format |

Turn on **Copy Textures** to copy images into `textures/` next to the JSON. Choose **Source Folders** to keep the source hierarchy or **Blender Collections** to use the order of collections and subcollections. **Detect and Ignore Collection Folders** skips folders with the given name. The default is `textures` and it also matches `Textures`. With **Copy Textures** off, PNGs and other supported source images stay where they are. EXR images still get exported as PNGs.

- **Spine 3.8, 4.2 and 4.3.** The JSON's `skeleton.images` sets the Images folder. With copied textures it is `./textures/`. Attachment paths start inside that folder, for example `Body/Head`. If an existing Spine project keeps its old Images path on import, set the Images node to the exported texture folder.
- **DragonBones 5.5.** The `*_ske.json` file uses display paths such as `textures/Body/Head` for loose images. A DragonBones atlas uses matching display paths as region names and has its own `*_tex.json` and PNG.
- **Rigby2D.** For a Spine export with loose images, Rigby2D uses the Images folder and attachment path. For an atlas export, it matches attachment paths or names to atlas region names. In the browser, select the JSON, atlas and page PNGs together. For a single file, save as `.rigby` to embed the images.

The **Spine-IO** tab in the 3D Viewport sidebar has Quick Export and the blend mode controls. Quick Export remembers the last path and format.

## Rigs and animation

If the scene has no armature, Spine-IO exports the meshes in the active view layer under one root bone. The bone exists only in the JSON. For an orthographic camera, the export uses its framing and layer order. The exporter skips Grease Pencil.

Keep the rig's neutral root at the origin. The exporter uses the original 90-degree root rotation. Spine-IO triangulates quads and n-gons, builds the mesh hull, and exports UVs and internal edges. It supports weighted and unweighted meshes. You can change the rig scale and the default limit of four bone influences per vertex in the export config. For an unparented mesh, the armature modifier tells the exporter which rig to use.

Animation comes from the Action slot assigned to the armature. Export is limited to planar FK channels from one Action. Euler animation uses the configured rotation axis. Quaternion and axis-angle keys are sampled around that axis. Bake IK, constraints, or NLA animation to FK in Blender first. The exporter skips driven opacity.

## Images and blend modes

EXR textures are converted to PNG with the scene's colour settings, even with **Copy Textures** off. The exporter uses the mesh's first material slot. Image sequences need numbered files on disk. To hold a drawing on screen as in HandOff, set **Frames** to 1 on the image texture node and keyframe **Offset** whenever the drawing changes. Spine IO samples the scene's frame range and writes attachment changes, including keyed visibility and crop placement.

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

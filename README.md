Spine-IO
Open source Spine and DragonBones JSON exporter for Blender, with OCA/OCO-friendly image paths

Author: Simon Heggie
Status: Experimental (Alpha)
Blender: 4.5 LTS and later
License: GPL-3.0 license

CLICK THE VIDEO THUMBNAIL BELOW TO SEE A DEMONSTRATION:

[![EP-0001 Blender–Spine IO pre-release](https://img.youtube.com/vi/62W1ierof6g/maxresdefault.jpg)](https://odysee.com/@DigitalArtFreedom:6/EP-0001_Blender-Spine-IO_pre-release)

### What is Spine-IO?

Spine-IO exports Blender armatures, meshes, weights, UVs, planar FK animation, and image sequences to Spine and DragonBones JSON.

For now this is just an exporter, but I called this IO because Importing is planned.

## Installation and export

1. In Blender 4.5 or later, open **Edit → Preferences → Get Extensions** and choose **Install from Disk**. Select the release ZIP.
2. Save your blend file and select the armature you want to export.
3. Open **File → Export → Spine / DragonBones (.json)**. Choose a format and enable **Copy Textures** if you want a self-contained set of loose images.

| Format | Output version | Receiver |
| --- | --- | --- |
| Spine 4.3.39-beta | `4.3.39-beta` | Existing Spine IO projects |
| Spine 4.2 | `4.2.0` | Spine 4.2 and Rigby2D |
| Spine 3.8 | `3.8.99` | Spine 3.8 and Rigby2D |
| DragonBones 5.5 | `5.5` | COA Tools 2 data version and Rigby2D |

The **Spine-IO** sidebar tab offers Quick Export with the last used path and the selected format. It also lists blend modes for selected mesh materials.

DragonBones exports produce `*_ske.json` and can copy loose textures. Rigby2D can resolve these images by path. A receiver that requires a texture atlas needs a separate packing step.

## CURRENT WORKING FEATURES
✔ Full Mesh Pipeline

Tris, quads, ngons → correctly triangulated

Internal edges supported

Spine-compatible edge encoding

Automatic hull detection

Works for weighted and unweighted meshes

✔ Bones & Armature

All bones exported with correct parent hierarchy

Bone lengths correctly computed

Accurate transforms using local rig-space frame

Auto-scaled export (or constant scale mode)

✔ Weights

Up to 4 influences per vertex (configurable)

Automatic fallback bones

Correct per-bone coordinates in Spine space

✔ Animations

Exports the active Action slot assigned to the armature. Euler animation uses the configured rotation axis. Quaternion and axis-angle animation are sampled around that axis.

✔ Materials → Blend Modes

Normal, Screen, Additive and Multiply use transparent and emission shaders, as in HandOff Scene Contents. Existing BLEND-MODE node groups still export with their original mapping. HandOff Hard Light exports as Normal and is recorded in the export log.

✔ Image Sequences

Numbered image sequences follow Blender’s image-user timing. For HandOff-style stepped exposures, set **Frames** to 1 and animate **Offset**. The exporter creates attachment swaps for the active drawings and follows keyed render visibility and crop placement. It samples whole frames across the scene playback range with the armature’s active Action.

Copied textures are placed under `textures/` with their folder structure. Without **Copy Textures**, the JSON references the original files. Keep the loose images available at those paths.

✔ Automatic Parenting Fix

Weighted meshes get properly attached to the correct armature bones even if the mesh was left unparented in Blender.

## Current limitations

- The exporter retains the existing 90° root convention. Keep the rig’s neutral root at the origin.
- The animation targets are 2D and export the planar FK channels of one active Action. IK, constraints, NLA blending, and driven opacity need separate baking or authoring.
- Each exported mesh uses its first material slot. Sequences need readable, numbered source images on disk.

## Development

Run the regression scene on the supported Blender versions.

```sh
blender -b --factory-startup --python-exit-code 1 --python tests/blender_export.py
blender --command extension build --source-dir spine_io --output-dir dist
```

## ROADMAP — NEXT FEATURES TO ADD
🔥 High Priority (Character Animation Requirements)

Correct world → Spine transform (remove 90° hack)

Add support for controller bones (non-deforming bones)

Driver support

especially bone-driven alpha

later: shader-based effects or colour drivers

IK and Constraints


🔥 Medium Priority

Multiple Action export → multiple Spine animations

Skin swapping (Spine skins)

Slot colour and dark-color export

Two-colour tint support

Automatic PSD/Krita layer naming → slot names

🔥 Low Priority (but eventually needed)

Full Importer for Spine → Blender

UI merging for multi-rig scenes

Export presets (profiles for Godot/Armory/Unity)

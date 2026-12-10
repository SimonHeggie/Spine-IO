Spine IO 0.0.4
Simon Heggie · GPL-3.0-or-later · Blender 4.5 LTS and later

Save the blend file and select the armature. Choose File → Export →
Spine / DragonBones (.json) and pick Spine 4.3.39-beta, 4.2, 3.8,
or DragonBones 5.5. DragonBones targets use the COA Tools 2 data
version. Rigby2D reads Spine 4.2, Spine 3.8 and DragonBones 5.5.

The Spine-IO sidebar provides Quick Export and material blend modes.
The exporter reads the armature’s active Action slot and exports
planar FK animation, mesh attachments, weights and numbered image
sequences. Enable Copy Textures to package loose images beside the
JSON. DragonBones exports produce a _ske.json file and loose images.
An atlas can be packed separately when the destination needs one.

"""Texture blending in scene-linear light, matching HandOff Scene Contents.

Transparent BSDF supplies the backdrop multiplier, and Emission adds light.
Source alpha weights both terms. The original surface remains available on
the node group so removing the blend can reconnect it.
"""

import bpy


BLEND_MODE_ITEMS = [
    ('NONE', "None", "Use the material's original surface", 0),
    ('NORMAL', "Normal", "Alpha over", 1),
    ('ADD', "Screen", "Screen blend", 2),
    ('LUMINOSITY', "Additive", "Add light to the backdrop", 3),
    ('MULTIPLY', "Multiply", "Tint the backdrop", 4),
]
SPINE_BLEND = {'NORMAL': 'normal', 'ADD': 'screen',
               'LUMINOSITY': 'additive', 'MULTIPLY': 'multiply'}
LEGACY_SOCKETS = {'normal': 'NORMAL', 'alpha over': 'NORMAL', 'add': 'ADD',
                  'luminosity': 'LUMINOSITY', 'multiply': 'MULTIPLY'}
GROUP_NAME = "Spine IO Blend"


def material_surface(mat):
    if not mat.node_tree:
        return None
    output = next((node for node in mat.node_tree.nodes
                   if node.type == 'OUTPUT_MATERIAL' and node.is_active_output), None)
    return output.inputs["Surface"] if output else None


def _blend_group(node):
    return node.type == 'GROUP' and node.node_tree and node.node_tree.get("spine_io_blend")


def detect_material_blend_mode(mat):
    surface = material_surface(mat)
    if surface is None or not surface.is_linked:
        return 'NONE'
    link = surface.links[0]
    node = link.from_node
    if _blend_group(node):
        return link.from_socket.name
    if node.type == 'GROUP' and node.node_tree and node.node_tree.name.startswith("BLEND-MODE"):
        return LEGACY_SOCKETS.get(link.from_socket.name.lower(), 'NONE')
    if node.label == "Isolated Layer: Normal" and node.inputs[1].is_linked:
        node = node.inputs[1].links[0].from_node
    # HandOff Scene Contents puts an Opacity multiplier on the texture alpha.
    if mat.node_tree.nodes.get("Opacity") is None:
        return 'NONE'
    if node.type == 'MIX_SHADER':
        return 'NORMAL'
    if node.type == 'BSDF_TRANSPARENT':
        return 'MULTIPLY'
    if node.type == 'ADD_SHADER' and node.inputs[0].is_linked:
        transparent = node.inputs[0].links[0].from_node
        color = transparent.inputs.get("Color")
        if color and not color.is_linked:
            return 'LUMINOSITY'
        if color and color.is_linked:
            mix = color.links[0].from_node
            screen = any(inp.is_linked and inp.links[0].from_node.label == "1 - Colour"
                         for inp in mix.inputs)
            return 'ADD' if screen else 'UNSUPPORTED'
    return 'NONE'


def _build_group():
    group = next((group for group in bpy.data.node_groups
                  if group.get("spine_io_blend")), None)
    if group:
        return group
    group = bpy.data.node_groups.new(GROUP_NAME, "ShaderNodeTree")
    group["spine_io_blend"] = True
    for name, kind in (("Color", "Color"), ("Alpha", "Float"), ("Original", "Shader")):
        socket = group.interface.new_socket(name=name, in_out='INPUT', socket_type="NodeSocket" + kind)
        if name == "Alpha":
            socket.default_value = 1
    for mode in SPINE_BLEND:
        group.interface.new_socket(name=mode, in_out='OUTPUT', socket_type="NodeSocketShader")
    nodes, links = group.nodes, group.links
    source = nodes.new("NodeGroupInput")
    result = nodes.new("NodeGroupOutput")
    source.location = (-780, 160)
    result.location = (590, 160)
    color, alpha = source.outputs["Color"], source.outputs["Alpha"]

    def shader(kind, x, y):
        node = nodes.new("ShaderNode" + kind)
        node.location = (x, y)
        return node

    def weighted_color(base, term, y):
        mix = shader("Mix", -290, y)
        mix.data_type = 'RGBA'
        inputs = {socket.identifier: socket for socket in mix.inputs}
        inputs["A_Color"].default_value = (base, base, base, 1)
        links.new(alpha, inputs["Factor_Float"])
        links.new(term, inputs["B_Color"])
        return next(socket for socket in mix.outputs if socket.identifier == "Result_Color")

    clear = shader("BsdfTransparent", 0, 480)
    opaque = shader("Emission", 0, 220)
    links.new(color, opaque.inputs["Color"])
    normal = shader("MixShader", 330, 480)
    links.new(alpha, normal.inputs[0])
    links.new(clear.outputs[0], normal.inputs[1])
    links.new(opaque.outputs[0], normal.inputs[2])
    links.new(normal.outputs[0], result.inputs["NORMAL"])

    emission = shader("Emission", 0, -40)
    links.new(weighted_color(0, color, -40), emission.inputs["Color"])
    additive = shader("AddShader", 330, 170)
    links.new(clear.outputs[0], additive.inputs[0])
    links.new(emission.outputs[0], additive.inputs[1])
    links.new(additive.outputs[0], result.inputs["LUMINOSITY"])

    multiply = shader("BsdfTransparent", 0, -360)
    links.new(weighted_color(1, color, -350), multiply.inputs["Color"])
    links.new(multiply.outputs[0], result.inputs["MULTIPLY"])

    inverse = shader("VectorMath", -550, -670)
    inverse.operation = 'SUBTRACT'
    inverse.inputs[0].default_value = (1, 1, 1)
    links.new(color, inverse.inputs[1])
    screen = shader("BsdfTransparent", 0, -670)
    links.new(weighted_color(1, inverse.outputs[0], -670), screen.inputs["Color"])
    screen_add = shader("AddShader", 330, -290)
    links.new(screen.outputs[0], screen_add.inputs[0])
    links.new(emission.outputs[0], screen_add.inputs[1])
    links.new(screen_add.outputs[0], result.inputs["ADD"])
    return group


def image_texture(material):
    """Prefer the image that actually feeds the active surface."""
    if not material or not material.node_tree:
        return None
    surface = material_surface(material)
    queue = [surface.links[0].from_node] if surface is not None and surface.is_linked else []
    seen = set()
    for node in queue:
        if node in seen:
            continue
        seen.add(node)
        if node.type == 'TEX_IMAGE' and node.image:
            return node
        queue.extend(link.from_node for socket in node.inputs for link in socket.links)
    return next((node for node in material.node_tree.nodes
                 if node.type == 'TEX_IMAGE' and node.image), None)


def get_blend_mode(material):
    mode = detect_material_blend_mode(material)
    return next((item[3] for item in BLEND_MODE_ITEMS if item[0] == mode), 0)


def set_blend_mode(material, value):
    mode = next(item[0] for item in BLEND_MODE_ITEMS if item[3] == value)
    surface = material_surface(material)
    if surface is None:
        return
    nodes, links = material.node_tree.nodes, material.node_tree.links
    link = surface.links[0] if surface.is_linked else None
    group = link.from_node if link and _blend_group(link.from_node) else None
    if mode == 'NONE':
        if group:
            original = group.inputs["Original"]
            if original.is_linked:
                links.new(original.links[0].from_socket, surface)
            else:
                links.remove(link)
            if hasattr(material, "surface_render_method"):
                material.surface_render_method = group["original_render_method"]
            nodes.remove(group)
        elif (link and link.from_node.type == 'GROUP' and link.from_node.node_tree
              and link.from_node.node_tree.name.startswith("BLEND-MODE")):
            original = link.from_node.inputs.get("Shader")
            if original and original.is_linked:
                links.new(original.links[0].from_socket, surface)
            else:
                links.remove(link)
        return
    if not group:
        texture = image_texture(material)
        if not texture:
            return
        group = nodes.new("ShaderNodeGroup")
        group.node_tree = _build_group()
        group.label = GROUP_NAME
        group.location = (surface.node.location.x - 220, surface.node.location.y)
        if link:
            links.new(link.from_socket, group.inputs["Original"])
        links.new(texture.outputs["Color"], group.inputs["Color"])
        opacity = nodes.get("Opacity")
        alpha = (opacity.outputs[0] if opacity and opacity.type == 'MATH'
                 else texture.outputs["Alpha"])
        links.new(alpha, group.inputs["Alpha"])
        if hasattr(material, "surface_render_method"):
            group["original_render_method"] = material.surface_render_method
    links.new(group.outputs[mode], surface)
    if hasattr(material, "surface_render_method"):
        material.surface_render_method = 'BLENDED'

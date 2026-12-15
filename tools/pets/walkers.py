"""Rebuild web/src/pets/walkers.glb in Blender 4.5 from the three CC0 GLBs.

Run in a directory with the source models listed in assets.md, using
Blender's Python module: python /path/to/tools/pets/walkers.py
"""
from math import exp
from pathlib import Path

import bpy
import bmesh

OUTPUT = Path(__file__).resolve().parents[2] / "web/src/pets/walkers.glb"
MODELS = ["holland-lop-rabbit", "golden-retriever-puppy", "realistic-kitten"]


def shape(index, obj):
    # Blender coordinates: the snout points towards -Y, the floor is Z=0.
    # GLB splits vertex positions at UV seams. Weld before smoothing to
    # keep the silhouette watertight when the decimator collapses edges.
    mesh = bmesh.new()
    mesh.from_mesh(obj.data)
    bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=0.0001)
    mesh.to_mesh(obj.data)
    mesh.free()
    vertices = obj.data.vertices
    floor = min(v.co.z for v in vertices)
    scale = [2.28, 2.48, 2.25][index] / (max(v.co.z for v in vertices) - floor)
    for vertex in vertices:
        x, forward, z = vertex.co.x * scale, -vertex.co.y * scale, (vertex.co.z - floor) * scale
        if index == 0:
            # Broaden the haunches, lower the stance and soften the chest.
            rear = exp(-((forward + 0.62) / 0.75) ** 2)
            x *= 1.06 + 0.11 * rear
            z *= 1 - 0.10 * rear
            forward *= 1.19
        elif index == 1:
            # Fuller puppy cheeks and a longer stride between the paws.
            x *= 1 + 0.10 * exp(-((z - 1.71) / 0.52) ** 2)
            forward *= 1 + 0.09 * exp(-(z / 0.45) ** 2)
        else:
            # Keep the kitten's pointed ears, round the skull and shorten the legs.
            skull = exp(-((z - 1.65) / 0.57) ** 2 - ((forward - 0.85) / 0.62) ** 2)
            x *= 1.13 + 0.24 * skull
            z -= 0.14 * min(z / 0.7, 1)
            forward = forward * 1.06 + 0.10 * skull
        vertex.co = (x, -forward, z)

    smooth = obj.modifiers.new("Soften scan ridges", "SMOOTH")
    smooth.factor = 0.44
    smooth.iterations = 2
    bpy.ops.object.modifier_apply(modifier=smooth.name)
    lod = obj.modifiers.new("Garden LOD", "DECIMATE")
    lod.ratio = 0.16
    lod.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier=lod.name)
    bpy.ops.object.shade_smooth()


def simplify_material(obj):
    # Retain only albedo. The game supplies its own lighting and fur colours.
    mat = obj.active_material
    tree = mat.node_tree
    bsdf = next(node for node in tree.nodes if node.type == 'BSDF_PRINCIPLED')
    diffuse = bsdf.inputs["Base Color"].links[0].from_node
    diffuse.image.scale(384, 384)
    diffuse.image.pack()
    for node in list(tree.nodes):
        if node not in (diffuse, bsdf) and node.type != 'OUTPUT_MATERIAL':
            tree.nodes.remove(node)
    bsdf.inputs['Roughness'].default_value = 1
    bsdf.inputs['Metallic'].default_value = 0


bpy.ops.wm.read_factory_settings(use_empty=True)
for i, source in enumerate(MODELS):
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.import_scene.gltf(filepath=str(Path(source + ".glb").resolve()))
    model = bpy.context.active_object
    model.name = f"Pet{i}"
    shape(i, model)
    simplify_material(model)
    print(model.name, len(model.data.polygons))

bpy.ops.export_scene.gltf(filepath=str(OUTPUT), export_format="GLB", export_image_format="JPEG",
                          export_jpeg_quality=92, export_tangents=False, export_animations=False)

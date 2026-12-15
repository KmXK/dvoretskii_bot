"""Build the fur-bearing body meshes using bpy 4.5. See assets.md."""

from pathlib import Path

import bpy

# isort: split
# Importing bpy registers the bmesh module.
import bmesh
import numpy as np
from skimage.measure import marching_cubes

OUTPUT = Path(__file__).resolve().parents[2] / "web/src/pets/walkers.glb"


def rabbit():
    # Work in game coordinates. Mirror the haunches, shoulders and toe pads
    # before extracting one continuous surface, even where the legs fold.
    unit = 0.021
    origin = np.array([-1.12, -0.16, -1.65])
    x, y, z = [
        axis.astype("f") * unit + start
        for axis, start in zip(np.ogrid[:108, :98, :151], origin.astype("f"))
    ]
    x = abs(x)
    field = np.full((108, 98, 151), 10, "f")

    def volume(center, radii, blend, tilt=0):
        dx, dy, dz = x - center[0], y - center[1], z - center[2]
        c, s = np.cos(tilt), np.sin(tilt)
        a, b, d = radii
        dist = (
            (dx / a) ** 2 + ((dy * c - dz * s) / b) ** 2 + ((dz * c + dy * s) / d) ** 2
        ) ** 0.5
        dist = (dist - 1) * min(radii)
        mix = np.maximum(0, blend - abs(field - dist))
        field[:] = np.minimum(field, dist) - mix**2 / (4 * blend)

    volume((0, 0.84, -0.49), (0.755, 0.785, 0.837), 0.12)
    volume((0, 0.848, 0.276), (0.664, 0.674, 0.786), 0.22, -0.14)
    volume((0, 1.18, 0.41), (0.484, 0.445, 0.49), 0.16)
    volume((0.491, 0.554, -0.566), (0.399, 0.563, 0.621), 0.051, -0.13)
    volume((0.575, 0.117, -0.356), (0.225, 0.125, 0.479), 0.047)
    volume((0.309, 0.406, 0.632), (0.209, 0.403, 0.211), 0.083, 0.147)
    volume((0.306, 0.146, 0.791), (0.224, 0.155, 0.307), 0.066)
    for i in (-1, 0, 1):
        volume(
            (0.306 + i * 0.143, 0.103, 1.012 - abs(i) * 0.045),
            (0.097, 0.112, 0.157),
            0.022,
        )
    np.maximum(field, 0.009 - y, out=field)
    verts, faces, *_ = marching_cubes(field, 0)
    verts = verts * unit + origin
    mesh = bpy.data.meshes.new("Lop")
    mesh.from_pydata([(x, -z, y) for x, y, z in verts], [], faces.tolist())
    obj = bpy.data.objects.new("Lop", mesh)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    return obj


def young_animal(cat):
    source = "realistic-kitten" if cat else "golden-retriever-puppy"
    bpy.ops.import_scene.gltf(filepath=str(Path(source + ".glb").resolve()))
    obj = bpy.context.active_object
    obj.data.materials.clear()
    mesh = bmesh.new()
    mesh.from_mesh(obj.data)
    bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=0.0001)
    floor = min(v.co.z for v in mesh.verts)
    scale = (2.52 if cat else 2.58) / (max(v.co.z for v in mesh.verts) - floor)
    # The animated head overlaps a rounded neck. Trim away the original
    # head and ears, preserving the kitten's raised tail at full length.
    cutoff = 1.53 if cat else 1.31
    for v in mesh.verts:
        x, y, z = v.co.x * scale, (v.co.z - floor) * scale, -v.co.y * scale
        if cat:
            # Curve the tail away from the head in the front view.
            angle = 0.946 * np.clip((-z - 0.903) / 0.375, 0, 1)
            c, s = np.cos(angle), np.sin(angle)
            v.co = (
                x * c * 1.064 + (y - 1.11) * s,
                -(z * 1.03 - 0.105),
                1.11 + (y - 1.11) * c - x * s,
            )
        else:
            v.co = (x * 0.966, -(z * 0.946 + 0.067), y)
    bmesh.ops.delete(
        mesh,
        geom=[v for v in mesh.verts if v.co.z > cutoff and (not cat or -v.co.y > 0)],
        context="VERTS",
    )
    lip = [v for v in mesh.verts if v.is_boundary]
    for v in lip:
        v.co.z = cutoff
    bmesh.ops.holes_fill(mesh, edges=[edge for edge in mesh.edges if edge.is_boundary])
    mesh.to_mesh(obj.data)
    mesh.free()
    # Extend the neck into the head so yaw and nods don't expose a cut edge.
    bpy.ops.mesh.primitive_uv_sphere_add(
        location=(0, -0.61 if cat else -0.302, cutoff - 0.03)
    )
    neck = bpy.context.active_object
    neck.scale = (0.436, 0.52, 0.425) if cat else (0.545, 0.709, 0.55)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.join()
    obj.data.remesh_voxel_size = 0.02
    bpy.ops.object.voxel_remesh()
    return obj


bpy.ops.wm.read_factory_settings(use_empty=True)
for kind in range(3):
    bpy.ops.object.select_all(action="DESELECT")
    obj = rabbit() if kind == 0 else young_animal(kind == 2)
    obj.name = f"Pet{kind}"
    mesh = bmesh.new()
    mesh.from_mesh(obj.data)
    bmesh.ops.recalc_face_normals(mesh, faces=list(mesh.faces))
    mesh.to_mesh(obj.data)
    mesh.free()

    smooth = obj.modifiers.new("Smooth", "SMOOTH")
    smooth.factor = 0.62
    smooth.iterations = 4 if not kind else 7
    bpy.ops.object.modifier_apply(modifier=smooth.name)
    if kind:
        neck = obj.vertex_groups.new(name="Neck")
        for vertex in obj.data.vertices:
            weight = np.exp(
                -(((vertex.co.z - (1.53 if kind == 2 else 1.31)) / 0.205) ** 2)
            )
            if vertex.co.y < 0.8:
                neck.add([vertex.index], float(weight), "REPLACE")
        smooth = obj.modifiers.new("Blend collar", "SMOOTH")
        smooth.vertex_group = neck.name
        smooth.factor = 0.9
        smooth.iterations = 82
        bpy.ops.object.modifier_apply(modifier=smooth.name)
        obj.vertex_groups.clear()
    lod = obj.modifiers.new("Reduce", "DECIMATE")
    lod.ratio = 9200 / sum(len(face.vertices) - 2 for face in obj.data.polygons)
    lod.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier=lod.name)
    bpy.ops.object.shade_smooth()
    print(obj.name, len(obj.data.polygons))

bpy.ops.export_scene.gltf(
    filepath=str(OUTPUT),
    export_materials="NONE",
    export_texcoords=False,
    export_normals=False,
    export_animations=False,
)

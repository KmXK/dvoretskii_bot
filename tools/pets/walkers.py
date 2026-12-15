"""Build the fur-bearing body meshes using bpy 4.5. See assets.md."""

from pathlib import Path

import bpy

# isort: split
# Importing bpy registers the bmesh module.
import bmesh
import numpy as np
from skimage.measure import marching_cubes

OUTPUT = Path(__file__).resolve().parents[2] / "web/src/pets/walkers.glb"


def sculpt(puppy):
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

    if puppy:
        # Standing spaniel. Keep the same head socket as the sitting puppy.
        volume((0, 1.02, -0.25), (0.546, 0.53, 0.914), 0.11)
        volume((0, 1.035, 0.345), (0.572, 0.599, 0.511), 0.15)
        volume((0, 1.387, 0.441), (0.49, 0.429, 0.452), 0.137)
        volume((0, 1.055, -0.633), (0.539, 0.523, 0.531), 0.116)
        volume((0.34, 0.765, -0.641), (0.261, 0.457, 0.313), 0.093, 0.24)
        volume((0.345, 0.443, -0.768), (0.172, 0.337, 0.181), 0.075, 0.268)
        volume((0.351, 0.792, 0.386), (0.24, 0.475, 0.268), 0.088)
        volume((0.35, 0.411, 0.391), (0.182, 0.345, 0.192), 0.085, -0.106)
        for paw in (-0.69, 0.485):
            volume((0.35, 0.137, paw), (0.216, 0.157, 0.296), 0.067)
            for toe in (-1, 0, 1):
                volume(
                    (0.35 + toe * 0.126, 0.104, paw + 0.159 - 0.032 * abs(toe)),
                    (0.09, 0.114, 0.139),
                    0.027,
                )
        volume((0, 1.325, -1.192), (0.116, 0.118, 0.377), 0.075, -0.48)
        volume((0, 1.502, -1.478), (0.093, 0.155, 0.099), 0.047, -0.527)
    else:
        # The folded hind leg carries the weight. Keep the flank above
        # the heel and taper the brisket into the two short forelegs.
        volume((0, 0.793, -0.668), (0.774, 0.79, 0.856), 0.12)
        volume((0, 0.731, 0.134), (0.679, 0.685, 0.93), 0.249, -0.23)
        volume((0, 0.563, 0.648), (0.655, 0.487, 0.493), 0.176, -0.135)
        volume((0, 1.031, 0.428), (0.505, 0.397, 0.443), 0.142)
        volume((0.486, 0.639, -0.749), (0.392, 0.513, 0.632), 0.072, -0.386)
        volume((0.665, 0.158, -0.47), (0.219, 0.164, 0.492), 0.036, -0.044)
        volume((0.298, 0.351, 0.777), (0.212, 0.346, 0.238), 0.131, 0.19)
        volume((0.292, 0.127, 0.892), (0.226, 0.147, 0.302), 0.081)
        for i in (-1, 0, 1):
            # Toes peek out from under the folded haunch.
            volume(
                (0.672 + i * 0.124, 0.127, -0.087 - abs(i) * 0.038),
                (0.092, 0.116, 0.172),
                0.024,
            )
            volume(
                (0.292 + i * 0.144, 0.096, 1.099 - abs(i) * 0.045),
                (0.099, 0.109, 0.146),
                0.022,
            )
    np.maximum(field, 0.009 - y, out=field)
    verts, faces, *_ = marching_cubes(field, 0)
    verts = verts * unit + origin
    mesh = bpy.data.meshes.new("Standing" if puppy else "Lop")
    mesh.from_pydata([(x, -z, y) for x, y, z in verts], [], faces.tolist())
    obj = bpy.data.objects.new("Standing" if puppy else "Lop", mesh)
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
for kind in range(4):
    bpy.ops.object.select_all(action="DESELECT")
    obj = sculpt(kind == 3) if kind in (0, 3) else young_animal(kind == 2)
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
    if kind in (1, 2):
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

"""Gornitsa GLB inspection. Adapted from studioigor-skill/scripts/templates/blender/preview.py.
Copyright (c) 2026 studioigor, MIT (see LICENSE). Run in a fresh background process only.
"""
import hashlib
from pathlib import Path
import argparse
import json
import math
import os
import sys
import time

import bpy
from mathutils import Vector

HELPER = "PV_"   # prefix for the preview's helper objects


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="preview.py")
    ap.add_argument("--out", required=True)
    ap.add_argument("--glb", type=Path, required=True)
    ap.add_argument("--root", help="Import subtree by Blender object name")
    ap.add_argument("--turntable", type=int, default=4)
    ap.add_argument("--size", type=int, default=512)
    ap.add_argument("--elev", type=float, default=22.0)
    ap.add_argument("--azim", type=float, default=-35.0)
    ap.add_argument("--ortho", action="store_true")
    ap.add_argument("--transparent", action="store_true")
    ap.add_argument("--bg", default="#2b2e35")
    return ap.parse_args(argv)


def fail(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.stdout.flush()
    sys.exit(1)


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_linear(h):
    h = h.lstrip("#")
    return [srgb_to_linear(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4)]


def setp(obj, attr, value):
    """Sets a property if it exists in this Blender version (the API changes between versions)."""
    if hasattr(obj, attr):
        try:
            setattr(obj, attr, value)
        except (TypeError, AttributeError, ValueError):
            pass


# ------------------------------------------------------------------ loading

def target_objects(a):
    if "FINISHED" not in bpy.ops.import_scene.gltf(filepath=str(a.glb.resolve())):
        fail("GLB import failed")
    objs = list(bpy.context.scene.objects)
    if a.root:
        root = bpy.context.scene.objects.get(a.root)
        if root is None:
            fail("unknown --root")
        objs = [root, *root.children_recursive]
    vl = bpy.context.view_layer
    objs = [o for o in objs if o.type == "MESH"
            and o.name in vl.objects and not o.hide_render and not o.name.startswith(HELPER)
            and not any(s in o.name for s in ("-col", "-colonly", "-convcolonly", "-navmesh"))]
    if not objs:
        fail("nothing to render: no visible meshes")
    keep = set(objs)
    for obj in bpy.context.scene.objects:
        if obj not in keep and obj.type in {"MESH", "CURVE", "FONT", "META", "SURFACE", "LIGHT", "CAMERA"}:
            obj.hide_render = True
    return objs


def bounds(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    lo = Vector((math.inf,) * 3)
    hi = Vector((-math.inf,) * 3)
    tris = 0
    for o in objs:
        ev = o.evaluated_get(dg)
        for c in ev.bound_box:
            w = ev.matrix_world @ Vector(c)
            lo = Vector(map(min, lo, w))
            hi = Vector(map(max, hi, w))
        if o.type == "MESH":
            me = ev.to_mesh()
            me.calc_loop_triangles()
            tris += len(me.loop_triangles)
            ev.to_mesh_clear()
    return lo, hi, tris


# ------------------------------------------------------------------ studio

def orbit_dir(azim_deg, elev_deg):
    """Unit vector from the center to the camera/light. Azimuth 0 is the front (the -Y side,
    where the model faces); negative is to the right when looking at the model."""
    az, el = math.radians(azim_deg), math.radians(elev_deg)
    return Vector((-math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))


def setup_studio(a, lo, hi):
    scene = bpy.context.scene
    center = (lo + hi) / 2
    radius = max((hi - lo).length / 2, 1e-3)

    pivot = bpy.data.objects.new(HELPER + "Pivot", None)
    scene.collection.objects.link(pivot)
    pivot.location = center

    cam_data = bpy.data.cameras.new(HELPER + "Cam")
    cam = bpy.data.objects.new(HELPER + "Cam", cam_data)
    scene.collection.objects.link(cam)
    cam.parent = pivot
    direction = orbit_dir(a.azim, a.elev)
    cam.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    cam_data.clip_end = radius * 500
    scene.camera = cam
    if a.ortho:
        cam_data.type = "ORTHO"
        cam_data.ortho_scale = radius * 2.3
        dist = radius * 4
    else:
        cam_data.lens = 50
        dist = radius / math.sin(cam_data.angle / 2)
    cam.location = direction * dist
    cam_data.clip_start = max(radius / 500, 0.001)
    fit_camera(cam, pivot, lo, hi, a)

    return pivot


def fit_camera(cam, pivot, lo, hi, a):
    """Adjusts distance/ortho_scale so the asset fills ~88% of the frame in ALL
    turntable angles (the scale is the same across frames — they can be compared)."""
    from bpy_extras.object_utils import world_to_camera_view
    scene = bpy.context.scene
    corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    n = max(a.turntable, 1)
    for _ in range(4):
        extent = 0.0
        for i in range(n):
            pivot.rotation_euler = (0, 0, math.radians(360 * i / n))
            bpy.context.view_layer.update()
            for c in corners:
                p = world_to_camera_view(scene, cam, c)
                extent = max(extent, abs(p.x - 0.5), abs(p.y - 0.5))
        k = extent / 0.44
        if abs(k - 1) < 0.01:
            break
        if cam.data.type == "ORTHO":
            cam.data.ortho_scale *= k
        else:
            cam.location *= k
    pivot.rotation_euler = (0, 0, 0)


def workbench_colors(objs):
    """Workbench in TEXTURE mode uses the active image node and the material's viewport color:
    make the Base Color texture active; for flat materials copy their color into it."""
    for o in objs:
        for slot in o.material_slots:
            m = slot.material
            if not m or not m.node_tree:
                continue
            bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if not bsdf:
                continue
            sock = bsdf.inputs["Base Color"]
            if sock.is_linked and sock.links[0].from_node.type == "TEX_IMAGE":
                m.node_tree.nodes.active = sock.links[0].from_node
            else:
                m.diffuse_color = tuple(sock.default_value)


def setup_render(a):
    scene = bpy.context.scene
    r = scene.render
    r.resolution_x = r.resolution_y = a.size
    r.resolution_percentage = 100
    r.film_transparent = a.transparent
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA" if a.transparent else "RGB"
    vs = scene.view_settings
    setp(vs, "view_transform", "Standard")   # art bible palette without AgX washing it out
    setp(vs, "look", "None")
    r.engine = "BLENDER_WORKBENCH"
    shading = scene.display.shading
    shading.light = "STUDIO"
    shading.color_type = "TEXTURE"
    shading.background_type = "WORLD"
    shading.show_cavity = True
    shading.show_shadows = False
    scene.world = bpy.data.worlds.new(HELPER + "World")
    scene.world.color = hex_linear(a.bg)


def render(path):
    bpy.context.scene.render.filepath = path
    t = time.monotonic()
    bpy.ops.render.render(write_still=True)
    if not os.path.isfile(path):
        fail(f"render did not write {path}")
    return time.monotonic() - t


def main():
    a = parse_args()
    if not bpy.app.background or bpy.data.filepath or bpy.data.is_dirty:
        fail("Use an empty background process, never an open project")
    if not all(map(math.isfinite, (a.elev, a.azim))) or not -90 <= a.elev <= 90:
        fail("Invalid camera angles")
    if not (1 <= a.turntable <= 36 and 64 <= a.size <= 2048):
        fail("Use 1–36 views, 64–2048 px")
    if a.glb.suffix.lower() != ".glb" or not a.glb.is_file():
        fail("Expected a local GLB")
    source = hashlib.sha256(a.glb.read_bytes()).hexdigest()
    out = Path(a.out)
    out.mkdir(parents=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = target_objects(a)
    lo, hi, tris = bounds(objs)
    if not tris or (hi - lo).length < 1e-6:
        fail("Empty geometry")
    setup_render(a)
    workbench_colors(objs)
    pivot = setup_studio(a, lo, hi)
    views = []
    for i in range(a.turntable):
        angle = 360 * i / a.turntable
        pivot.rotation_euler = (0, 0, math.radians(angle))
        path = out / f"view_{i:02d}.png"
        seconds = render(str(path.resolve()))
        views.append(dict(file=path.name, azimuth=a.azim + angle, seconds=round(seconds, 3)))
    result = dict(source_sha256=source, root=a.root, blender=bpy.app.version_string,
                  triangles=tris, bounds_m=[round(v, 5) for v in hi - lo],
                  meshes=len(objs), size=a.size, engine="WORKBENCH", ortho=a.ortho,
                  elevation=a.elev, transparent=a.transparent, background=a.bg, views=views)
    with (out / "preview.json").open("x", encoding="utf8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main()

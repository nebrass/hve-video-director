"""Trusted Blender-only entry point. Never load an input scene or execute job code."""

import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camera
import studio
from contract import read, validate_spec, write


def material(name, rgb, metal=.35, glow=0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*rgb, 1)
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = .29
    if glow:
        bsdf.inputs["Emission Color"].default_value = (*rgb, 1)
        bsdf.inputs["Emission Strength"].default_value = glow
    return mat


def solid(name, at, dims, mat, *, sphere=False, parent=None, subject=True):
    if sphere:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=.5)
    else:
        bpy.ops.mesh.primitive_cube_add(size=1)
    obj = bpy.context.object
    obj.name, obj.scale = name, dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.parent = parent
    obj.location = at
    obj.data.materials.append(mat)
    if not sphere:
        bevel = obj.modifiers.new("Milled edges", "BEVEL")
        bevel.width, bevel.segments = min(.12, min(dims) * .28), 5
        obj.modifiers.new("Face normals", "WEIGHTED_NORMAL")
    obj["subject"] = subject
    return obj


def build(spec):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new("Midnight")
    scene.world.color = (.008, .019, .036)
    scene.view_settings.view_transform = "Standard"
    scene.render.resolution_x = spec["width"]
    scene.render.resolution_y = spec["height"]
    scene.render.resolution_percentage = 100
    scene.render.fps, scene.frame_end = spec["fps"], spec["frames"]
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    studio.lighting(bpy, scene)
    alloy = material("Titanium", (.19, .32, .44), .7)
    ink = material("Slate", (.026, .07, .125))
    accent = material("Signal", tuple((v / 255) ** 2.2 for v in bytes.fromhex(spec["accent"])), .2, .4)
    copper = material("Copper", (.92, .35, .065), .45, .3)
    light = material("Ceramic", (.72, .84, .94))
    solid("Backdrop", (0, 6, 0), (70, .3, 60), ink, subject=False)
    parts = []
    if spec["preset"] == "dashboard":
        # Abstract UI plate: no captured pixels, business data, labels or personal information.
        panel = solid("Display", (0, 0, 0), (6.4, .28, 3.72), alloy)
        solid("Glass", (0, -.17, 0), (6.14, .12, 3.46), ink, parent=panel)
        for i in range(3):
            solid("Status", (-2.73 + .23 * i, -.25, 1.43), (.12, .06, .12),
                  (accent, light, copper)[i], sphere=True, parent=panel)
        for i, width in enumerate((1.02, .72, .88, .67)):
            solid("Rail", (-2.23, -.28, .85 - .4*i), (width, .06, .09), alloy, parent=panel)
        for i in range(3):
            x = -1.36 + 1.42 * i
            tile = solid("Module", (x+.54, -.28, .68), (1.26, .12, .84), alloy)
            solid("Inset", (.0, -.09, .0), (.84, .09, .14), (accent, light, copper)[i], parent=tile)
            parts.append(tile)
        for i in range(17):
            z = -.86 + .34*math.sin(i*.48) + .022*i
            solid("Timeline", (-1.31+i*.245, -.32, z), (.13, .12, .13), accent, sphere=True)
    else:
        solid("Ground", (0, 0, -2.2), (70, 70, .22), ink, subject=False)
        if spec["preset"] in ("architecture", "fly-through"):
            for i in range(3):
                plane = solid(f"Layer {i+1}", (0, 0, (i-1)*.72), (5.6, 3.1, .19), alloy)
                parts.append(plane)
                solid("Bus", (0, -1.55, 0), (4.7, .036, .055), accent, parent=plane)
                for x in (-1.75, 0, 1.75):
                    solid("Replica", (x, 0, .25), (1.24, 1.54, .36), ink, parent=plane)
                    solid("Core", (x, 0, .45), (.86, .95, .06), copper if x == 0 else accent, parent=plane)
        else:
            hit = spec["preset"] == "request-hit"
            stations = [(-3, 0), (-1, 0), (1, 0), (3, 0)]
            for i, (x, y) in enumerate(stations):
                slab = solid(("Gateway", "Service", "Cache", "Storage")[i], (x, y, -.12),
                             (1.42, 1.78, .6), alloy)
                solid("Socket", (0, 0, .34), (1.09, 1.38, .13), ink, parent=slab)
                solid("Address", (0, -.85, .13), (.84, .1, .12),
                      alloy if i == 3 and hit else accent, parent=slab)
                if i:
                    solid("Link", (x-1, y, .03), (.72, .12, .08), alloy if i == 3 and hit else accent)
            pulse = solid("Request", (0, 0, .6), (.45, .45, .45), copper, sphere=True)
            route = [0, 1, 2, 1, 0] if hit else [0, 1, 2, 3, 2, 1, 0]
            for i, index in enumerate(route):
                fraction = i / (len(route)-1)
                at = spec["offset"] + 1 + round((spec["motion_frames"]-spec["offset"]-1)*.9*fraction)
                camera.key(pulse, "location", at, (stations[index][0], 0, .66))
    return scene, parts


def portals(scene, spec):
    alloy = bpy.data.materials["Titanium"]
    floor, top = -2.1, camera.ceiling(scene)
    for left, right, heading in list(camera.corridor(bpy, scene, spec)):
        for at in (left, right):
            post = solid("Portal", (at.x, at.y, (floor+top) / 2), (.35, .55, top - floor), alloy, subject=False)
            post.rotation_euler.z = heading


def main(folder):
    request = read(folder / "request.json")
    if bpy.app.version_cycle != "release":
        raise ValueError("pre-release Blender is not supported")
    if request["action"] == "probe":
        write(folder / "response.json", {"version": bpy.app.version_string, "cycles": studio.devices(bpy),
                                        "build": bpy.app.build_hash.decode("ascii"),
                                        "cycle": bpy.app.version_cycle,
                                        "blender": True, "activity": "enumerated"})
        return
    spec = validate_spec(request["spec"])
    for margin in (1, 1.25, 1.6, 2.1):
        scene, parts = build(spec)
        camera.animate(bpy, scene, parts, spec, margin, request["action"] == "intrusion")
        if spec["preset"] == "fly-through":
            portals(scene, spec)
        checked = studio.audit(bpy, scene, spec)
        if checked["passed"] or request["action"] == "intrusion":
            break
    if not checked["passed"]:
        write(folder / "response.json", checked)
        return
    scene.frame_set(1)
    scene.render.filepath = "//frames/"
    path = str(folder / "shot.blend")
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False, compress=False)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    audit = studio.audit(bpy, scene, spec)
    if not audit["passed"] or audit["samples"] != checked["samples"]:
        raise ValueError("evaluated camera, lens or geometry changed on reopen")
    configured = studio.configure(bpy, scene, spec)
    numbers = request["numbers"]
    if not all(type(n) is int and 1 <= n <= spec["frames"] for n in numbers):
        raise ValueError("invalid render interval")
    elapsed = studio.render(bpy, scene, folder, numbers)
    audit.update(version=bpy.app.version_string, configured=configured, frame_seconds=elapsed,
                 backend=spec["backend"], reopened=True, active="unknown")
    write(folder / "response.json", audit)


if __name__ == "__main__":
    main(Path(sys.argv[sys.argv.index("--") + 1]).resolve())

"""EL4CTEO studio, evaluated-bounds and batch adaptations. See compat/blender."""

import math
import os
import time


def lighting(bpy, scene):
    from mathutils import Vector
    for name, location, color, power, size in (
        ("Key", (-4, -5, 7), (.78, .92, 1), 850, 5),
        ("Rim", (4, 3, 5), (.28, .72, 1), 1050, 4),
        ("Fill", (4, -6, 1), (1, .68, .38), 350, 4),
    ):
        light = bpy.data.lights.new(name, "AREA")
        light.shape, light.energy, light.size, light.color = "DISK", power, size, color
        obj = bpy.data.objects.new(name, light)
        scene.collection.objects.link(obj)
        obj.location = location
        obj.rotation_euler = (-Vector(location)).to_track_quat("-Z", "Y").to_euler()


def errors(bounds, safe):
    return [side for side, actual, limit, sign in zip(
        ("left", "bottom", "right", "top"), bounds, safe, (1, 1, -1, -1)
    ) if (actual - limit) * sign < -1e-5]


def audit(bpy, scene, spec):
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector
    samples, failures = [], []
    for n in range(1, spec["frames"] + 1):
        scene.frame_set(n)
        graph = bpy.context.evaluated_depsgraph_get()
        cam = scene.camera.evaluated_get(graph)
        points, parts = [], []
        for obj in scene.objects:
            if not obj.get("subject"):
                continue
            subject = obj.evaluated_get(graph)
            parts.append([obj.name, *subject.matrix_world.translation])
            points.extend(world_to_camera_view(scene, cam, subject.matrix_world @ Vector(v))
                          for v in subject.bound_box)
        if not points or not all(math.isfinite(v) for p in points for v in p):
            raise ValueError("invalid subject bounds")
        x, y, z = zip(*points)
        bounds = [min(x), min(y), max(x), max(y)]
        issues = errors(bounds, spec["safe"])
        if min(z) < cam.data.clip_start or max(z) > cam.data.clip_end:
            issues.append("depth")
        if issues:
            failures.append({"frame": n, "edges": issues})
        samples.append({"frame": n, "bounds": bounds, "camera": list(cam.matrix_world.translation),
                        "lens": cam.data.lens, "parts": sorted(parts)})
    return {"passed": not failures, "failures": failures, "samples": samples}


def devices(bpy):
    prefs = bpy.context.preferences.addons["cycles"].preferences
    result = {}
    for name in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"):
        try:
            prefs.compute_device_type = name
            available = prefs.get_devices_for_type(name)
        except (TypeError, RuntimeError, AttributeError):
            continue
        if available:
            result[name] = [d.name for d in available if d.type == name and getattr(d, "meets_driver_requirement", True)]
    return result


def configure(bpy, scene, spec):
    backend = spec["backend"]
    if backend == "EEVEE":
        scene.render.engine = "BLENDER_EEVEE"
        scene.eevee.taa_render_samples = spec["samples"]
        return []
    scene.render.engine = "CYCLES"
    scene.cycles.samples = spec["samples"]
    scene.cycles.seed = spec["seed"]
    scene.cycles.use_denoising = spec["samples"] >= 4
    scene.cycles.max_bounces = 3
    if backend == "CPU":
        scene.cycles.device = "CPU"
        return ["CPU"]
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = backend
    selected = [d for d in prefs.get_devices_for_type(backend)
                if d.type == backend and getattr(d, "meets_driver_requirement", True)]
    wanted = [selected[n].id for n in spec["devices"] if n >= 0]
    hybrid = -1 in spec["devices"]
    for device in prefs.devices:
        device.use = (device.type == backend and device.id in wanted) or (hybrid and device.type == "CPU")
    if hybrid and not any(d.use and d.type == "CPU" for d in prefs.devices):
        raise ValueError("requested hybrid rendering unavailable")
    if not wanted or not prefs.has_active_device():
        raise ValueError("requested accelerator not available; refusing CPU substitution")
    scene.cycles.device = "GPU"
    # Blender denoises on the CPU by default, which can take longer than the render. Verified on NVIDIA only.
    if backend in ("OPTIX", "CUDA") and hasattr(scene.cycles, "denoising_use_gpu"):
        scene.cycles.denoising_use_gpu = True
    return [d.name for d in prefs.devices if d.use]


def render(bpy, scene, folder, numbers):
    durations = []
    for n in numbers:
        scene.frame_set(n)
        path = folder / ("%06d.png" % n)
        tmp = folder / ("%06d.partial.png" % n)
        tmp.unlink(missing_ok=True)
        scene.render.filepath = str(tmp)
        start = time.monotonic()
        result = bpy.ops.render.render(write_still=True)
        if result != {"FINISHED"} or not tmp.is_file() or not tmp.stat().st_size:
            raise RuntimeError(f"render failed for frame {n}")
        os.replace(tmp, path)
        durations.append(time.monotonic() - start)
    return durations

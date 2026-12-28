"""DisturbedMediaGroup rig, framing and stagger adaptations. See compat/blender."""

from math import cos, radians, sin


def distance(width, height, lens, aspect, safe):
    left, bottom, right, top = safe
    return lens / 36 * max(width / (right - left), height * aspect / (top - bottom))


def key(owner, field, frame, value):
    setattr(owner, field, value)
    if not owner.keyframe_insert(data_path=field, frame=frame):
        raise ValueError(f"could not key {field}")


def animate(bpy, scene, parts, spec, margin=1, intrusion=False):
    def place(name, data=None):
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        return obj

    end = spec["motion_frames"]
    start = 1 + spec["offset"]
    span = end - start
    if span < 2:
        raise ValueError("camera motion needs at least three visible source frames")
    safe = spec["safe"]
    aspect = scene.render.resolution_x / scene.render.resolution_y
    panel = spec["preset"] == "dashboard"
    lens = 52 if panel else 42
    pivot = place("Orbit")
    dolly = place("Dolly")
    dolly.parent = pivot
    cam = place("Camera", bpy.data.cameras.new("Lens"))
    cam.parent = dolly
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = 36
    cam.data.shift_x = (1 - safe[0] - safe[2]) / 2
    cam.data.shift_y = (1 - safe[1] - safe[3]) / (2 * aspect)
    cam.rotation_euler.x = radians(90)
    scene.camera = cam
    d = distance(7.4 if panel else 10, 4.4 if panel else 6.4, lens, aspect, safe) * margin
    tilt = 0 if panel else radians(-27)
    turn = radians(7 if panel else 23) if spec["move"] in ("arc", "exploded", "flight") else 0
    slide = 0.42 if spec["move"] == "parallax" else 0
    # Blender's native key insertion uses the active action slot, including on camera data.
    # After the move lands, a 2% drift carries the reading hold through the outgoing handle.
    for t in (0, .45, .86, None):
        frame = spec["frames"] if t is None else start + round(span * t)
        remain = 0 if t is None else 1 - t / .86
        drift = 0 if t is None else .02
        key(pivot, "rotation_euler", frame, (tilt, 0, -turn * remain))
        key(dolly, "location", frame, (slide * remain, -d * (1 + drift + remain * (.65 if spec["move"] == "flight" else .18)), 0))
        key(cam.data, "lens", frame, lens - 3 * remain)
    if intrusion:
        key(dolly, "location", start + round(span * .45), (-d * .6, -d, 0))
    if spec["move"] == "exploded" or spec["preset"] == "architecture":
        for i, part in enumerate(parts):
            base = part.location.copy()
            target = base.copy()
            target.z += (i - (len(parts)-1) / 2) * (.85 if not panel else .08)
            at = start + round(span * (.08 + .3 * i / len(parts)))
            key(part, "location", at, base)
            key(part, "location", at + max(1, round(span * .44)), target)
    return d


def corridor(bpy, scene, spec):
    """Two portals the camera crosses and two it stops short of, as (left, right, heading) posts.

    Each post stands outside every sightline to the subject, so a portal never hides it.
    """
    from mathutils import Vector
    first, end = 1 + spec["offset"], spec["motion_frames"]
    views, places = [], {}
    crossings = [first + round((end - first) * t) for t in (.25, .55)]
    for n in sorted({*crossings, *(first + round((end - first) * i / 24) for i in range(25)), spec["frames"]}):
        scene.frame_set(n)
        graph = bpy.context.evaluated_depsgraph_get()
        eye = scene.camera.evaluated_get(graph).matrix_world.translation.copy()
        corners = [o.evaluated_get(graph).matrix_world @ Vector(v)
                   for o in scene.objects if o.get("subject") for v in o.bound_box]
        places[n] = eye, scene.camera.parent.parent.evaluated_get(graph).rotation_euler.z
        views.append((eye, corners))
    rest = places[spec["frames"]][0]
    for center, heading in [places[n] for n in crossings] + [(rest * t, 0) for t in (.62, .4)]:
        across, ahead = Vector((cos(heading), sin(heading), 0)), Vector((-sin(heading), cos(heading), 0))
        reach = [0]
        for eye, corners in views:
            gap = (center - eye).dot(ahead)
            if gap > 0:
                reach += [(eye + (c - eye) * (gap / (c - eye).dot(ahead)) - center).dot(across) for c in corners]
        yield center + across * (min(reach) - .8), center + across * (max(reach) + .8), heading


def ceiling(scene):
    scene.frame_set(1)
    return scene.camera.matrix_world.translation.z + 3

"""Offline shot contract. No device discovery, Blender imports or network access."""

import hashlib
import json
import math
import os
import re
import tempfile
import time
import uuid
from contextlib import contextmanager
from decimal import Decimal, ROUND_CEILING
from pathlib import Path


PACKAGE = Path(__file__).resolve().parent
PIN = PACKAGE.parents[1] / "compat/blender/sources.json"
STATE = ".hve/blender.json"
PRESETS = ("architecture", "fly-through", "request-hit", "request-miss", "dashboard")
BACKENDS = ("CPU", "METAL", "OPTIX", "CUDA", "HIP", "ONEAPI", "EEVEE")
TRANSITION = {"quick": "0.4", "medium": "0.7", "slow": "1.2"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def identity(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read(path):
    require(not path.is_symlink(), "unexpected linked record")
    data = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(data, dict), "expected JSON object")
    return data


def own(root, name):
    path = root / name
    require(path.resolve().is_relative_to(root.resolve()) and path.resolve() == root.resolve() / name,
            "shot path must stay inside its workspace, without links")
    return path


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(canonical(data) + b"\n")
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)


@contextmanager
def locked(project, wait=0):
    """Exclusive across processes. Fail at once unless the caller can afford to wait."""
    path = own(project, ".hve/blender.lock")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        give_up = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= give_up:
                    raise
                time.sleep(.05)
        yield handle


def builder():
    pin = read(PIN)
    require(pin["version"] == 1 and len(pin["sources"]) == 2, "invalid Blender adapter pin")
    for name in ("camera.py", "studio.py", "build.py", "local.py", "contract.py", "releases.py"):
        require(checksum(PACKAGE / name) == pin["adapters"][name], f"unverified Blender adapter: {name}")
    for source in pin["sources"]:
        require(checksum(PIN.parent / source["notice"]) == source["files"]["LICENSE"], "notice mismatch")
    return identity(pin)


def safe_rectangle(pixels, width, height):
    require(isinstance(pixels, list) and len(pixels) == 4 and all(type(n) is int for n in pixels),
            "expected left, top, right, bottom in pixels")
    left, top, right, bottom = pixels
    require(0 <= left < right <= width and 0 <= top < bottom <= height, "invalid safe rectangle")
    return [left / width, (height - bottom) / height, right / width, (height - top) / height]


def number(value):
    require(re.fullmatch(r"\d{1,5}(?:\.\d{1,6})?s?", str(value)), "expected nonnegative seconds")
    return Decimal(str(value).removesuffix("s"))


def bindings(frames, brief):
    result = {}
    for index, frame in enumerate(frames):
        extra = frame["extra"]
        if extra.get("capture") != "blender":
            require("blender_shot" not in extra, "orphan blender_shot")
            continue
        sid = extra.get("blender_shot", "")
        require(re.fullmatch(r"[a-z][a-z0-9-]{0,47}", sid) and sid not in result, "invalid or duplicate shot ID")
        require(brief.get("visual_ceiling") == "derived", "flat ceiling bars generated 3D")
        clip = extra.get("clip", "")
        require(re.fullmatch(r"public/clips/scene-\d{2,}-[a-z0-9-]+\.mp4", clip)
                and sum(f["extra"].get("clip") == clip for f in frames) == 1, "invalid or shared output path")
        require(extra.get("clip_audio", "none") == "none" and not extra.get("recording"),
                "illustrations are silent and cannot replay a recording")
        start, end = number(extra.get("clip_in", 0)), number(extra.get("clip_out"))
        speed, slot = number(extra.get("speed", 1)), number(frame["duration"])
        require(Decimal("0.1") <= speed <= 5 and slot > 0 and abs(end - start - speed * slot) < Decimal("0.0001"),
                "clip trim, speed and storyboard duration disagree")
        handle = Decimal(0)
        if index + 1 < len(frames):
            nxt = frames[index + 1]
            transition = nxt.get("transition_in") or brief["transition_style"]
            if transition in ("crossfade", "metallic-swoosh"):
                handle = Decimal(TRANSITION[nxt["extra"].get("transition_speed", brief["transition_speed"])])
        count = int(((end + speed * handle) * 30).to_integral_value(rounding=ROUND_CEILING))
        require(3 <= count <= 18000, "shot must contain 3–18000 delivery frames")
        result[sid] = dict(clip=clip, src=frame["src"], frames=count, start=float(start), end=float(end),
                           speed=float(speed), handle=float(handle), canvas=brief["aspect_ratio"].split()[-1],
                           intent=identity([frame["title"], frame["scene"], frame["narrative"],
                                            extra.get("camera"), extra.get("goal")]))
    if result and brief.get("product_surface") == "ui" and brief.get("mode") != "tutorial":
        require(any(f["extra"].get("capture") in ("screenshot", "screencast", "screen-recording", "supplied")
                    for f in frames), "Blender illustration cannot satisfy real UI coverage")
    return result


def validate_spec(spec):
    keys = {"version", "preset", "width", "height", "safe", "fps", "frames", "seed", "accent",
            "samples", "move", "backend", "devices", "stage", "motion_frames", "offset"}
    require(isinstance(spec, dict) and spec.keys() == keys and spec["version"] == 1, "unexpected shot fields")
    for key, low, high in (("width", 64, 4096), ("height", 64, 4096), ("fps", 12, 60),
                           ("seed", 0, 2**31-1), ("frames", 3, 36000), ("samples", 1, 1024),
                           ("motion_frames", 3, 36000), ("offset", 0, 36000)):
        require(type(spec[key]) is int and low <= spec[key] <= high, f"invalid {key}")
    require(spec["width"] % 2 == spec["height"] % 2 == 0 and
            spec["offset"] < spec["motion_frames"] <= spec["frames"], "invalid dimensions or timing")
    require(spec["preset"] in PRESETS and spec["stage"] in ("draft", "final"), "invalid preset or stage")
    require(spec["move"] in ("push-in", "arc", "parallax", "flight", "exploded"), "unsupported camera intent")
    require(isinstance(spec["accent"], str) and re.fullmatch("[0-9a-fA-F]{6}", spec["accent"]), "expected RGB hex")
    require(spec["backend"] in BACKENDS and isinstance(spec["devices"], list)
            and len(spec["devices"]) <= 16 and all(type(x) is int and -1 <= x <= 255 for x in spec["devices"])
            and len(set(spec["devices"])) == len(spec["devices"]), "invalid backend or device indices")
    require(bool(spec["devices"]) == (spec["backend"] not in ("CPU", "EEVEE")), "select exact GPU devices")
    require(spec["devices"] != [-1], "hybrid CPU participation also needs a GPU")
    rect = spec["safe"]
    require(isinstance(rect, list) and len(rect) == 4 and all(type(v) in (int, float) and math.isfinite(v)
            and 0 <= v <= 1 for v in rect) and rect[0] < rect[2] and rect[1] < rect[3], "invalid shot bounds")
    return spec


def make_spec(binding, options, stage):
    require(isinstance(options, dict) and options.keys() == {
        "preset", "safe_pixels", "fps", "seed", "accent", "samples", "move", "backend", "devices", "seconds"
    }, "provide exactly the documented shot options")
    require(type(options["seconds"]) is int and 1 <= options["seconds"] <= 86400, "invalid runtime limit")
    width, height = map(int, binding["canvas"].split("x"))
    safe = safe_rectangle(options["safe_pixels"], width, height)
    fps = options["fps"]
    require(type(fps) is int and 12 <= fps <= 60, "invalid source fps")
    params = {k: v for k, v in options.items() if k not in ("seconds", "safe_pixels")}
    if stage == "draft":
        width, height = (max(64, n // 8 * 2) for n in (width, height))
        params["samples"] = min(2, params["samples"])
    return validate_spec(dict(params, version=1, stage=stage, width=width, height=height, safe=safe,
                              frames=math.ceil(binding["frames"] * fps / 30),
                              motion_frames=math.ceil(binding["end"] * fps), offset=round(binding["start"] * fps)))


def decision(project):
    path = own(project, STATE)
    if not path.exists():
        return {"version": 1, "choice": "undecided", "shots": {}}
    data = read(path)
    require(data.get("version") == 1 and data.get("choice") in ("declined", "enabled", "approved")
            and isinstance(data.get("shots"), dict), "invalid Blender decision")
    return data


def decide(project, choice, options=None, bound=None):
    with locked(project):
        current = decision(project)
        if choice == "enabled" and current["choice"] == "approved":
            raise ValueError("already approved; revise only the selected shots")
        shots = {}
        if choice == "approved":
            require(current["choice"] in ("enabled", "approved"), "enable Blender first")
            require(bound and isinstance(options, dict) and bound.keys() == options.keys(), "shot scope mismatch")
            for sid, binding in bound.items():
                make_spec(binding, options[sid], "final")
                old = current["shots"].get(sid, {})
                shot = {"binding": binding, "options": options[sid]}
                same = all(old.get(k) == v for k, v in shot.items())
                shot["revision"] = old["revision"] if same else uuid.uuid4().hex
                shots[sid] = shot
        else:
            require(choice in ("enabled", "declined"), "invalid decision")
        write(own(project, STATE), {"version": 1, "choice": choice, "shots": shots})


def directory(project, sid, stage):
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,47}", sid) and stage in ("draft", "final"), "invalid shot")
    return own(project, f".hve/blender/{sid}/{stage}")


def job(project, sid, stage, shot):
    spec = make_spec(shot["binding"], shot["options"], stage)
    design = checksum(own(project, "DESIGN.md")) if stage == "final" else None
    return {"key": identity([shot, stage, design, builder()]), "spec": spec,
            "seconds": shot["options"]["seconds"], "clip": shot["binding"]["clip"],
            "count": shot["binding"]["frames"]}


def media(project, sid, stage, task):
    if stage == "final":
        return own(project, task["clip"])
    return directory(project, sid, stage) / "preview.mp4"


def verified(project, sid, stage, task):
    folder = directory(project, sid, stage)
    require(not (folder / "pending.json").exists(), "retake pending")
    seal = read(folder / "accepted.json")
    path = media(project, sid, stage, task)
    require(seal["key"] == task["key"] and path.is_file() and not path.is_symlink()
            and path.stat().st_size and checksum(path) == seal["media"], "stale or missing footage")
    return identity(seal)


def freshness(project, frames, brief):
    state = decision(project)
    bound = bindings(frames, brief)
    require(set(bound) == set(state["shots"]), "review changed or revoked Blender bindings")
    if not bound:
        return None
    require(state["choice"] == "approved", "review Blender shot scope")
    failures = {}
    hashes = {"phase-1": identity(state["shots"])}
    for sid, binding in bound.items():
        require(state["shots"][sid]["binding"] == binding, f"{sid}: binding changed; review storyboard")
    for phase, stage in (("phase-2", "draft"), ("phase-3", "final")):
        seals = {}
        for sid, shot in state["shots"].items():
            try:
                seals[sid] = verified(project, sid, stage, job(project, sid, stage, shot))
            except (ValueError, KeyError, OSError, TypeError) as error:
                failures.setdefault(phase, []).append(f"{sid}: {stage} not ready ({error})")
        hashes[phase] = identity([hashes["phase-1"], seals])
    hashes["phase-4"] = hashes["phase-5"] = identity(hashes)
    return {"issues": failures, "hashes": hashes}

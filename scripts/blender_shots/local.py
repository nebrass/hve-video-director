"""Process boundary and atomic clip delivery. Only the pinned builder imports bpy."""

import json
import os
import platform
import shutil
import struct
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from capture_screen import validate_clip_contract
from stitch_clip import sequence_command
from validate_brief import current_status, parse_brief, parse_storyboard, read_storyboard
from . import releases
from .contract import (PACKAGE, bindings, builder, checksum, decision, directory, identity,
                       job, locked, media, own, read, require, validate_spec, write)


def candidates(explicit=None):
    if explicit:
        return [Path(explicit).resolve(strict=True)]
    # A PATH shim or an older version may precede the preferred release.
    paths = []
    for entry in os.get_exec_path():
        if Path(entry).is_absolute():
            binary = shutil.which("blender", path=entry)
            if binary and Path(binary).is_absolute():
                paths.append(Path(binary))
    if platform.system() == "Darwin":
        for parent in (Path("/Applications"), Path.home() / "Applications"):
            paths.extend(parent.glob("Blender*.app/Contents/MacOS/Blender"))
    elif platform.system() == "Windows":
        paths.extend(Path("C:/Program Files/Blender Foundation").glob("Blender */blender.exe"))
    else:
        paths.extend([Path("/usr/bin/blender"), Path("/snap/bin/blender")])
        paths.extend(Path("/opt").glob("blender-*/blender"))
    # A macOS launcher symlink outside Blender.app cannot locate its bundled Python.
    return list(dict.fromkeys(p.resolve() if platform.system() == "Darwin" else p.absolute()
                              for p in paths if p.is_file()))


def invoke(executable, folder, request, timeout):
    builder()
    require(timeout > 0, "runtime exhausted")
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    response = folder / "response.json"
    response.unlink(missing_ok=True)
    write(folder / "request.json", request)
    cmd = [str(executable), "--background", "--factory-startup", "--disable-autoexec",
           "--python-exit-code", "1", "--python", str(PACKAGE / "build.py"), "--", str(folder)]
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "TEMP", "TMP", "TMPDIR", "SYSTEMROOT", "WINDIR", "USERPROFILE", "HOME",
        "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "LANG", "CUDA_VISIBLE_DEVICES",
        "HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "ONEAPI_DEVICE_SELECTOR",
    }}
    env.update(BLENDER_USER_CONFIG=str(folder / "config"), PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryFile() as log:
        deadline = time.monotonic() + timeout
        try:
            # Blender inherits this lock, so it stays held if the worker dies first (see jobs.halted).
            with locked(folder / "renderer") as lock, subprocess.Popen(
                    cmd, cwd=folder, stdin=subprocess.DEVNULL, env=env, stdout=log, stderr=subprocess.STDOUT,
                    pass_fds=() if os.name == "nt" else (lock.fileno(),)) as result:
                try:
                    while result.poll() is None:
                        require(not (folder / "cancelled").exists(), "render cancelled")
                        left = deadline - time.monotonic()
                        if left <= 0:
                            raise subprocess.TimeoutExpired(["Blender"], timeout)
                        try:
                            result.wait(timeout=min(.5, left))
                        except subprocess.TimeoutExpired:
                            pass
                finally:
                    if result.poll() is None:
                        result.kill()
                        result.wait()
        finally:
            # Also after a timeout: a retry cannot see this log, so leave it nothing to reuse.
            log.seek(0)
            fallback = any(b"falling back to cpu" in line.lower() for line in log)
            if fallback:
                response.unlink(missing_ok=True)
                for n in request.get("numbers", []):
                    (folder / f"{n:06}.png").unlink(missing_ok=True)
    require(not fallback, "Blender reported CPU fallback")
    require(result.returncode == 0 and response.is_file(),
            f"Blender exited {result.returncode} without verified output")
    return read(response)


def remaining(deadline):
    left = deadline - time.monotonic()
    require(left > 0, "runtime exhausted")
    return left


def probe(explicit=None, *, pin=None, offline=False, deadline=None):
    reports = []
    official = None
    if not (offline or explicit or pin):
        try:
            official = releases.latest()
        except (OSError, ValueError):
            pass
    for executable in candidates(explicit):
        limit = 30 if deadline is None else min(30, remaining(deadline))
        with tempfile.TemporaryDirectory() as tmp:
            try:
                data = invoke(executable, Path(tmp), {"action": "probe"}, limit)
                require(data.get("blender") is True, "not Blender")
                reports.append(dict(data, path=str(executable)))
            except (OSError, ValueError, subprocess.TimeoutExpired):
                reports.append({"path": str(executable), "activity": "unavailable"})
    selected, reason = releases.choose(reports, pin=pin, official=official, explicit=bool(explicit))
    return {"system": platform.system(), "machine": platform.machine(),
            "latest_stable": official, "selected": selected, "reason": reason,
            "wsl": "microsoft" in platform.release().lower(), "targets": reports}


def bound(project):
    plan = parse_brief(project / "project-plan.md")
    return bindings(parse_storyboard(read_storyboard(project)[1])["frames"], plan)


def current_job(project, sid, stage):
    state = decision(project)
    require(state["choice"] == "approved" and sid in state["shots"], "shot not approved")
    shot = state["shots"][sid]
    require(bound(project).get(sid) == shot["binding"], "review changed shot")
    status = current_status(project)[0]
    phase = "phase-1" if stage == "draft" else "phase-2"
    require(status["phases"][phase]["status"] == "fresh", f"{phase} must be fresh before {stage}")
    return job(project, sid, stage, shot)


def begin(project, sid, stage, *, transfer=False):
    with locked(project):
        task = current_job(project, sid, stage)
        pending = directory(project, sid, stage) / "pending.json"
        if pending.exists():
            prior = read(pending)
            require("quote" not in prior, "reconcile the connected job first")
            require(not transfer, "an attempt is pending; reconcile it, then --resume or retire it")
            require(not prior.get("transfer"), "reconcile and retire the transferred attempt first")
        if transfer:
            task["transfer"] = True
        release = releases.pinned(project)
        if release:
            task["release"] = release
        task["attempt"] = uuid.uuid4().hex
        write(pending, task)
        return task


def check_attempt(project, sid, stage, task):
    folder = directory(project, sid, stage)
    if "quote" in task:
        grant = read(folder / "dispatch.json")
        require(grant["state"] == "unknown" and grant["id"] == task["attempt"]
                and grant["policy"]["expires"] > time.time(), "expired or revoked grant")
    require(read(folder / "pending.json") == task
            and current_job(project, sid, stage)["key"] == task["key"], "revoked or superseded attempt")


def png(path, spec):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <=
            spec["width"] * spec["height"] * 6 + 1048576, "missing or oversized frame")
    with path.open("rb") as f:
        header = f.read(24)
        f.seek(-8, 2)
        require(header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR"
                and header[16:] == struct.pack(">II", spec["width"], spec["height"])
                and f.read() == b"IEND\xaeB`\x82", "invalid PNG dimensions or incomplete frame")
    return checksum(path)


def validate_audit(report, spec):
    require(report.get("passed") is True and report.get("reopened") is True and report.get("failures") == []
            and report["backend"] == spec["backend"], "render did not pass framing and reopen checks")
    samples = report["samples"]
    require([s["frame"] for s in samples] == list(range(1, spec["frames"] + 1)), "incomplete framing audit")
    require(samples[0]["camera"] != samples[-1]["camera"] and samples[0]["lens"] != samples[-1]["lens"],
            "static camera or missing lens curve")
    for sample in samples:
        left, bottom, right, top = sample["bounds"]
        a, b, c, d = spec["safe"]
        require(a-1e-5 <= left < right <= c+1e-5 and b-1e-5 <= bottom < top <= d+1e-5,
                "subject outside approved bounds")


def execute(executable, folder, spec, seconds, *, sample=False):
    """Resume intact frames from the same immutable cache, never just by filename."""
    deadline = time.monotonic() + seconds
    validate_spec(spec)
    wanted = [max(1, spec["frames"] // 2)] if sample else list(range(1, spec["frames"] + 1))
    index = folder / "frames.json"
    hashes = read(index) if index.exists() else {}
    missing = []
    for n in wanted:
        require(not (folder / "cancelled").exists(), "render cancelled")
        remaining(deadline)
        path = folder / f"{n:06}.png"
        if str(n) in hashes and path.is_file() and checksum(path) == hashes[str(n)]:
            continue
        hashes.pop(str(n), None)
        path.unlink(missing_ok=True)
        missing.append(n)
    if sample and not (folder / "response.json").is_file():
        missing = wanted  # The cached frame has no timing without its report.
    if missing or not (folder / "response.json").is_file():
        try:
            report = invoke(executable, folder, {"action": "render", "spec": spec, "numbers": missing},
                            remaining(deadline))
        finally:
            for n in missing:
                path = folder / f"{n:06}.png"
                if path.is_file():
                    hashes[str(n)] = png(path, spec)
            write(index, hashes)
    else:
        report = read(folder / "response.json")
    validate_audit(report, spec)
    return report


@contextmanager
def restoring(paths, folder):
    """Put earlier files back if publication fails; keep a backup that cannot be restored."""
    backups = {}
    try:
        for path in paths:
            if path.exists():
                backups[path] = folder / f"previous-{uuid.uuid4().hex}{path.suffix}"
                shutil.copy2(path, backups[path])
    except BaseException:
        for backup in backups.values():
            backup.unlink(missing_ok=True)
        raise
    try:
        yield
    except BaseException as error:
        failures = []
        for path in paths:
            try:
                if path in backups:
                    os.replace(backups[path], path)
                else:
                    path.unlink(missing_ok=True)
            except OSError as failure:
                failures.append(f"{failure}; previous copy: {backups.get(path, 'none')}")
        if failures:
            raise RuntimeError("publication and rollback failed: " + "; ".join(failures)) from error
        raise
    for backup in backups.values():
        try:
            backup.unlink(missing_ok=True)
        except OSError:
            pass  # Already published; a leftover private copy is harmless.


def publish(project, sid, stage, task, folder, report, *, deadline=None):
    deadline = deadline or time.monotonic() + task["seconds"]
    validate_audit(report, task["spec"])
    dest = media(project, sid, stage, task)
    dest.parent.mkdir(parents=True, exist_ok=True)
    state = directory(project, sid, stage)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        candidate = Path(tmp) / "verified.mp4"
        spec = task["spec"]
        cmd = sequence_command(folder, candidate, spec["fps"], task["count"])
        subprocess.run(cmd, timeout=remaining(deadline), check=True, capture_output=True)
        data = validate_clip_contract(candidate, task["count"] / 30, timeout=remaining(deadline))["streams"][0]
        require((data["width"], data["height"], int(data["nb_read_frames"]), data["color_space"]) ==
                (spec["width"], spec["height"], task["count"], "bt709"), "wrong delivery format")
        seal = {"key": task["key"], "attempt": task["attempt"], "media": checksum(candidate),
                "version": report["version"], "backend": spec["backend"], "frames": task["count"]}
        with locked(project):
            check_attempt(project, sid, stage, task)
            releases.remember(project, report["version"])
            with restoring((dest, state / "accepted.json"), state):
                os.replace(candidate, dest)
                write(state / "accepted.json", seal)
                (state / "pending.json").unlink()
    return seal


def render(project, sid, stage, explicit, sample, *, offline=False):
    task = current_job(project, sid, stage)
    start = time.monotonic()
    deadline = start + task["seconds"]
    selection = probe(explicit, pin=releases.pinned(project), offline=offline, deadline=deadline)
    remaining(deadline)
    info = selection["selected"]
    require(info, selection["reason"])
    executable = Path(info["path"])
    if not sample:
        task = begin(project, sid, stage)
    folder = directory(project, sid, stage)
    cache = own(folder, identity([task["key"], info, str(executable), sample]))
    cache.mkdir(parents=True, exist_ok=True)
    with locked(cache):
        report = execute(executable, cache, task["spec"], remaining(deadline), sample=sample)
        require(report["version"] == info["version"], "Blender changed after discovery")
        if sample:
            with locked(project):
                require(current_job(project, sid, stage)["key"] == task["key"], "shot changed during sample")
                releases.remember(project, report["version"])
            return {"selection": selection["reason"], "sample_seconds": report["frame_seconds"][0], "elapsed": time.monotonic()-start,
                    "configured": report["configured"], "active": report["active"], "version": report["version"]}
        seal = publish(project, sid, stage, task, cache, report, deadline=deadline)
        return dict(seal, selection=selection["reason"], blend=str(cache / "shot.blend"), elapsed=time.monotonic()-start)

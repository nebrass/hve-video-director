"""Portable, procedural-only Blender jobs. Never unpack paths selected by a worker."""

import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from . import releases
from .contract import (builder, checksum, directory, identity, locked, own, read, require,
                       validate_spec, write)
from .local import begin, check_attempt, execute, png, probe, publish, validate_audit


def job_id(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value), "invalid operation ID")
    return value


def order(task):
    data = {"version": 1, "id": task["attempt"], "builder": builder(), "spec": task["spec"],
            "seconds": task["seconds"]}
    if "quote" in task:
        data["quote"] = task["quote"]
    if "release" in task:
        data["release"] = task["release"]
    return data


def export(project, sid, stage, *, retry=False):
    if retry:
        task = read(directory(project, sid, stage) / "pending.json")
        require(task.get("transfer"), "this attempt was never transferred")
        check_attempt(project, sid, stage, task)
    else:
        task = begin(project, sid, stage, transfer=True)
    return order(task)


def retire(project, sid, stage, identifier):
    folder = directory(project, sid, stage)
    with locked(project):
        pending = folder / "pending.json"
        task = read(pending)
        require(task["attempt"] == job_id(identifier) and "quote" not in task,
                "wrong manual attempt; connected jobs require target cleanup")
        (folder / "accepted.json").unlink(missing_ok=True)
        pending.replace(folder / f"retired-{identifier}.json")
    return {"retired": identifier}


def validate_order(data, limit):
    require(isinstance(data, dict) and data.keys() - {"quote", "release"} == {"version", "id", "builder", "spec", "seconds"},
            "expected one procedural order without external assets")
    if "quote" in data:
        quote = data["quote"]
        require(isinstance(quote, dict) and quote.keys() == {"environment", "cents", "expires"}
                and isinstance(quote["environment"], str) and re.fullmatch("[0-9a-f]{64}", quote["environment"])
                and type(quote["cents"]) is int and quote["cents"] >= 0 and type(quote["expires"]) is int,
                "invalid worker quote")
    if "release" in data:
        releases.version(data["release"])
    job_id(data["id"])
    require(data["version"] == 1 and data["builder"] == builder(), "incompatible worker package")
    require(type(data["seconds"]) is int and 1 <= data["seconds"] <= limit, "outside worker time budget")
    validate_spec(data["spec"])


def private(folder, shared=0o077):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":  # Windows inherits the ACL of the operator's own spool folder.
        info = folder.stat()
        require(info.st_uid == os.getuid() and not info.st_mode & shared, "spool is open to other users")


def receive(root, data, limit):
    validate_order(data, limit)
    private(root, 0o022)
    folder = own(root, data["id"])
    private(folder)
    with locked(folder):
        path = folder / "order.json"
        if path.exists():
            require(read(path) == data, "operation ID already belongs to a different job")
        else:
            write(path, data)
        if not (folder / "state.json").exists():
            write(folder / "state.json", {"state": "ready", "remaining": data["seconds"]})
    return status(root, data["id"])


def status(root, identifier):
    folder = own(root, job_id(identifier))
    data = read(folder / "order.json")
    state = read(folder / "state.json")
    return dict(state, id=identifier, order=identity(data))


def cancel(root, identifier, *, stopped=False):
    folder = own(root, job_id(identifier))
    if stopped:
        # The operator checked for orphaned renders; a live worker still holds this lock.
        with locked(folder / "execution"), locked(folder, wait=60):
            state = status(root, identifier)
            if state["state"] in ("ready", "running", "failed", "cancelling"):
                (folder / "cancelled").touch()
                write(folder / "state.json", dict(state, state="cancelled"))
        return status(root, identifier)
    with locked(folder, wait=60):
        state = status(root, identifier)
        if state["state"] in ("ready", "running", "failed"):
            (folder / "cancelled").touch()
            state["state"] = "cancelling" if state["state"] == "running" else "cancelled"
            write(folder / "state.json", state)
    return status(root, identifier)


def work(root, identifier, executable, limit, *, resume=False, cents=0, offline=False, sample=False):
    folder = own(root, job_id(identifier))
    with locked(folder / "execution"):
        started = time.monotonic()
        with locked(folder, wait=60):
            data = read(folder / "order.json")
            validate_order(data, limit)
            state = status(root, identifier)
            if state["state"] == "done" and (sample or not resume):
                return state
            require(state["state"] == "ready" or
                    (resume and state["state"] in ("running", "failed", "done")), "not runnable; check status")
            require(not (folder / "cancelled").exists(), "cancelled")
            if "quote" in data:
                from .targets import environment
                quote = data["quote"]
                require(quote["cents"] == cents and quote["expires"] > time.time(), "expired or changed price")
                require("release" in data, "missing measured release")
            else:
                require(cents == 0, "manual jobs must be non-billable")
            if state["state"] == "running":
                state["remaining"] -= max(0, time.time() - state["started"])
            require(0 < state["remaining"] <= data["seconds"], "operation runtime exhausted")
            pin = state.get("version") or data.get("release")
            selection = probe(executable, pin=pin, offline=offline)
            chosen = selection["selected"]
            require(chosen, selection["reason"])
            require(state.get("build") in (None, chosen.get("build")), "Blender build changed; frames cannot mix")
            executable = Path(chosen["path"])
            spent = time.monotonic() - started
            if "quote" in data:
                require(environment(chosen)["environment"] == quote["environment"],
                        "worker hardware or runtime changed; remeasure")
                state["remaining"] = min(state["remaining"], quote["expires"] - time.time() + spent)
                require(state["remaining"] > spent, "expired quote")
            state.update(state="running", started=time.time() - spent, version=chosen["version"],
                         build=chosen.get("build"), selection=selection["reason"])
            write(folder / "state.json", state)
        try:
            report = execute(executable, folder, data["spec"], state["remaining"] - spent, sample=sample)
            require(report["reopened"], "scene not reopened")
            require(report["version"] == state["version"], "Blender changed during execution")
            state.update(state="ready" if sample else "done", version=report["version"])
        except BaseException:
            state.update(state="failed")
            raise
        finally:
            with locked(folder, wait=60):
                if (folder / "cancelled").exists():
                    state["state"] = "cancelled"
                state["remaining"] = max(0, state["remaining"] - (time.monotonic() - started))
                write(folder / "state.json", state)
    if sample:
        return dict(status(root, identifier), sample_seconds=report["frame_seconds"][0],
                    configured=report["configured"], active=report["active"])
    return status(root, identifier)


def files(spec):
    return ["shot.blend", "response.json", *(f"{i:06}.png" for i in range(1, spec["frames"]+1))]


def collect(root, identifier, output):
    folder = own(root, job_id(identifier))
    with locked(folder):
        require(status(root, identifier)["state"] == "done", "job is not complete")
        data = read(folder / "order.json")
        expected = read(folder / "frames.json")
        hashes = {}
        with zipfile.ZipFile(output, "w", allowZip64=True) as bundle:
            for name in files(data["spec"]):
                path = own(folder, name)
                hashes[name] = checksum(path)
                if name.endswith(".png"):
                    require(hashes[name] == expected[str(int(path.stem))], "changed frame; resume explicitly")
                bundle.write(path, name)
            bundle.writestr("receipt.json", json.dumps({"order": identity(data), "files": hashes}))


def cleanup(root, identifier):
    folder = own(root, job_id(identifier))
    with locked(folder / "execution"), locked(folder):
        state = status(root, identifier)
        require(state["state"] in ("cancelled", "failed", "done", "cleaned"), "job still active")
        # Keep the small receipt as a tombstone: a repeated submit must not run again.
        data = read(folder / "order.json")
        for name in files(data["spec"]) + ["frames.json", "request.json", "shot.blend1"]:
            own(folder, name).unlink(missing_ok=True)
        for number in range(1, data["spec"]["frames"]+1):
            own(folder, f"{number:06}.partial.png").unlink(missing_ok=True)
        write(folder / "state.json", {"state": "cleaned"})
    return status(root, identifier)


def largest(name, spec):
    if name.endswith(".png"):
        return spec["width"] * spec["height"] * 6 + 1048576
    if name == "response.json":
        return min(128_000_000, 65536 + spec["frames"] * 8192)  # A full scene audits to under 4 kB a frame.
    return 128_000_000


def verify_bundle(data, archive, folder):
    spec = data["spec"]
    expected = set(files(spec))
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        require(len(names) == len(expected)+1 and set(names) == expected | {"receipt.json"},
                "missing, duplicate or unexpected output")
        require(bundle.getinfo("receipt.json").file_size < 8_000_000, "oversized receipt")
        receipt = json.loads(bundle.read("receipt.json"))
        require(receipt["order"] == identity(data) and set(receipt["files"]) == expected,
                "result does not match this attempt")
        for name in sorted(expected):
            member = bundle.getinfo(name)
            require(member.compress_type == zipfile.ZIP_STORED and 0 < member.file_size <= largest(name, spec),
                    "unsupported or oversized job member")
            path = own(folder, name)
            with bundle.open(member) as part, path.open("xb") as out:
                shutil.copyfileobj(part, out)
            actual = png(path, spec) if name.endswith(".png") else checksum(path)
            require(actual == receipt["files"][name], "returned bytes disagree with receipt")
    report = read(folder / "response.json")
    version = releases.version(report["version"])
    if "release" in data:
        require(version == releases.version(data["release"]), "worker returned the wrong Blender release")
    validate_audit(report, spec)
    with (folder / "shot.blend").open("rb") as stream:
        require(stream.read(7) == b"BLENDER", "not a portable scene")
    return report


def accept(project, sid, stage, archive):
    state = directory(project, sid, stage)
    task = read(state / "pending.json")
    check_attempt(project, sid, stage, task)
    data = order(task)
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        report = verify_bundle(data, archive, Path(tmp))
        target = own(state, "returned-" + job_id(data["id"]))
        if not target.exists():
            Path(tmp).rename(target)
        else:
            require(all(checksum(own(target, f)) == checksum(Path(tmp) / f) for f in files(data["spec"])),
                    "conflicting results for the same attempt")
    return publish(project, sid, stage, task, target, report)

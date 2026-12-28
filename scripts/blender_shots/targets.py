"""Authorized whole-shot selection and the worker-side measurement contract."""

import io
import json
import math
import os
import platform
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import jobs, releases
from .contract import (BACKENDS, PACKAGE, builder, canonical, directory, identity, locked,
                       own, read, require, validate_spec, verified, write)
from .local import check_attempt, current_job, invoke, probe, remaining, validate_audit


OPERATIONS = ("capabilities", "measure", "submit", "run", "fetch", "status", "cancel", "cleanup")
GRACE = 5  # A worker must end its own sample before the controller gives up on the call.


def environment(info):
    details = dict(os=platform.system(), arch=platform.machine().lower(), cores=os.cpu_count(),
                   builder=builder(), version=info["version"], cycle=info["cycle"],
                   build=info["build"], cycles=info["cycles"])
    return dict(details, environment=identity(details), operations=list(OPERATIONS), protocol=1)


def measure(root, request, limit, executable=None):
    """Two adjacent frames under the worker's own deadline, cancellable by ID like any other job."""
    require("quote" not in request, "a probe must not submit an order")
    require("release" in request, "missing release selection")
    jobs.receive(root, request, limit)
    folder = own(root, request["id"])
    spec = request["spec"]
    middle = max(1, spec["frames"] // 2)
    with locked(folder / "execution", wait=1):
        started = time.monotonic()
        deadline = started + request["seconds"]
        with locked(folder, wait=60):
            require(read(folder / "state.json")["state"] == "ready", "sample cancelled or already used")
            write(folder / "state.json", {"state": "running", "remaining": request["seconds"], "started": time.time()})
        try:
            result = probe(executable, pin=request["release"], offline=True, deadline=deadline)
            require(result["selected"], result["reason"])
            require(not (folder / "cancelled").exists(), "cancelled")
            discovery = time.monotonic() - started
            report = invoke(Path(result["selected"]["path"]), folder,
                            dict(action="render", spec=spec, numbers=[middle, middle+1]), remaining(deadline))
            validate_audit(report, spec)
            sizes = [(folder / f"{n:06}.png").stat().st_size for n in (middle, middle+1)]
            elapsed = time.monotonic() - started - discovery
        finally:
            with locked(folder, wait=60):
                jobs.sweep(folder)
    first, warm = report["frame_seconds"]
    return dict(activity="render-tested", active=report["active"], configured=report["configured"],
                spec=identity(spec), seconds=warm, startup=max(0, elapsed-warm*2), discovery=discovery,
                bytes_per_frame=max(sizes), cold=first, version=report["version"])


def validate_target(target):
    require(isinstance(target, dict) and target.keys() == {"name", "transport", "queue_seconds", "mbps"},
            "invalid target fields")
    require(isinstance(target["name"], str) and re.fullmatch("[a-z][a-z0-9-]{0,47}", target["name"]),
            "use a short host alias, not a URL, user or address")
    require(target["transport"] in ("local", "process", "ssh"), "unsupported transport")
    require(type(target["queue_seconds"]) is int and target["queue_seconds"] >= 0
            and type(target["mbps"]) is int and target["mbps"] > 0, "need queue estimate and measured bandwidth")


def validate_policy(policy):
    require(isinstance(policy, dict) and policy.keys() == {
        "targets", "backends", "multi_gpu", "hybrid", "local_only", "expires", "max_cents", "probe_seconds",
    }, "invalid authorization fields")
    require(all(type(policy[k]) is bool for k in ("multi_gpu", "hybrid", "local_only")), "invalid scope")
    require(type(policy["expires"]) is int and policy["expires"] > time.time()
            and type(policy["max_cents"]) is int and policy["max_cents"] >= 0
            and type(policy["probe_seconds"]) is int and 2 * GRACE <= policy["probe_seconds"] <= 300, "expired or invalid limits")
    require(isinstance(policy["targets"], list) and 1 <= len(policy["targets"]) <= 12, "invalid target list")
    require(isinstance(policy["backends"], list) and policy["backends"]
            and all(b in BACKENDS for b in policy["backends"]), "invalid eligible backends")
    names = set()
    for target in policy["targets"]:
        validate_target(target)
        require(target["name"] not in names and (not policy["local_only"] or target["transport"] == "local"),
                "duplicate or disallowed external target")
        names.add(target["name"])


def variants(spec, info, policy):
    for backend in dict.fromkeys(policy["backends"]):
        if (spec["backend"] == "EEVEE") != (backend == "EEVEE"):
            continue  # never change the approved engine
        if backend in ("CPU", "EEVEE"):
            yield dict(spec, backend=backend, devices=[])
            continue
        indices = list(range(min(16, len(info["cycles"].get(backend, [])))))
        groups = [[i] for i in indices]
        if policy["multi_gpu"] and len(indices) > 1:
            groups.append(indices)
        for group in groups:
            yield dict(spec, backend=backend, devices=group)
            if policy["hybrid"] and len(group) < 16:
                yield dict(spec, backend=backend, devices=group+[-1])


def score(target, spec, info, sample, policy, seconds):
    require(info["protocol"] == 1 and set(OPERATIONS) <= set(info["operations"]) and info["builder"] == builder(),
            "worker lacks required capabilities")
    require(sample["activity"] == "render-tested" and sample["spec"] == identity(spec)
            and sample["version"] == info["version"], "unmeasured device or stale benchmark")
    require(type(info["cents"]) is int and 0 <= info["cents"] <= policy["max_cents"], "outside cost envelope")
    for key in ("startup", "discovery", "seconds", "bytes_per_frame"):
        value = sample[key]
        require(type(value) in (int, float) and math.isfinite(value) and value >= 0, "invalid measurement")
    require(sample["seconds"] > 0 and sample["bytes_per_frame"] > 0, "no measured work")
    size = sample["bytes_per_frame"] * spec["frames"] + len(canonical(spec)) + 2_000_000
    transfer = 0 if target["transport"] == "local" else size * 8 / (target["mbps"] * 1_000_000)
    # The worker repeats discovery before it renders, on the same budget.
    compute = sample["discovery"] + sample["startup"] + sample["seconds"] * spec["frames"]
    # Unmeasured, so conservative: packing, verification and encoding at 20 megapixels a second.
    finishing = 5 + spec["frames"] * spec["width"] * spec["height"] / 20_000_000
    total = compute + transfer + finishing + target["queue_seconds"]
    require(compute <= info["limit"] and total <= min(seconds, policy["expires"] - time.time()),
            "estimate exceeds deadline")
    return dict(target=target, spec=spec, sample=sample, info=info, compute=compute,
                estimated_bytes=size, transfer=transfer, finishing=finishing, total=total, cents=info["cents"])


def select(rows):
    require(rows, "no eligible measured target; use the approved alternative or review limits")
    newest = max(releases.version(row["info"]["version"]) for row in rows)
    rows = [row for row in rows if releases.version(row["info"]["version"]) == newest]
    fastest = min(row["total"] for row in rows)
    comparable = [row for row in rows if row["total"] <= fastest * 1.05]
    return min(comparable, key=lambda row: (row["target"]["transport"] != "local",
                                             row["cents"], row["total"], row["target"]["name"]))


class Transport:
    """Fixed worker operations only. No user-supplied executable, path or command from a job."""

    def __init__(self, target, project, binary=None, spool=None):
        validate_target(target)
        self.target = target
        if target["transport"] == "ssh":
            self.prefix = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                           "-o", "ForwardAgent=no", "--", target["name"], "hve-blender-worker"]
        else:
            if target["transport"] == "local":
                root = own(project, ".hve/blender/spool")
            else:
                require(spool is not None and not spool.resolve().is_relative_to(project.resolve()),
                        "separate worker needs its own --spool")
                root = spool.resolve()
            self.prefix = [sys.executable, "-B", str(PACKAGE.parent / "blender_worker.py"), "--root", str(root),
                           "--max-seconds", "86400"]  # The approved order stays the effective limit.
            if binary is not None:
                self.prefix.extend(["--blender", str(binary.resolve(strict=True))])

    def call(self, action, *, data=None, identifier=None, timeout=30, output=None, limit=1_000_000, resume=False):
        require(action in OPERATIONS, "unknown operation")
        args = [*self.prefix, action]
        if identifier is not None:
            args.append(jobs.job_id(identifier))
        if resume:
            require(action == "run", "only run supports worker resume")
            args.append("--resume")
        require(timeout > 0, "target deadline elapsed")
        sink = output if output is not None else io.BytesIO()
        exchange(args, canonical(data) if data is not None else b"", sink, timeout, limit)
        if output is not None:
            return None
        response = json.loads(sink.getvalue())
        require(isinstance(response, dict), "invalid worker response")
        return response


def stop(proc):
    """End the worker with everything it started; a killed wrapper must not leave Blender running."""
    if proc.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)


def exchange(args, body, sink, timeout, limit):
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    expired = threading.Event()
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, **group) as proc:
        timer = threading.Timer(timeout, lambda: (expired.set(), stop(proc)))
        timer.start()
        try:
            try:
                proc.stdin.write(body)
                proc.stdin.close()
            except BrokenPipeError:
                pass  # The exit status below explains it.
            size = 0
            while chunk := proc.stdout.read(65536):
                size += len(chunk)
                require(size <= limit, "worker response exceeds the approved size")
                sink.write(chunk)
            proc.wait()
        except BaseException:
            stop(proc)
            raise
        finally:
            timer.cancel()
    if expired.is_set():
        raise subprocess.TimeoutExpired(args[-1:], timeout)
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, args[-1:])


def eligible(info, policy):
    return (info.get("protocol") == 1 and info.get("builder") == builder()
            and set(OPERATIONS) <= set(info.get("operations", []))
            and isinstance(info.get("environment"), str) and re.fullmatch("[0-9a-f]{64}", info["environment"])
            and type(info.get("limit")) is int and info["limit"] > 0
            and type(info.get("cents")) is int and 0 <= info["cents"] <= policy["max_cents"])


def plan(task, policy, connect, still_allowed=lambda: True, track=lambda probe, active: None):
    validate_policy(policy)
    deadline = min(time.time()+policy["probe_seconds"], policy["expires"])
    rows, rejected = [], []
    for target in policy["targets"]:
        require(still_allowed(), "grant changed during discovery")
        try:
            transport = connect(target)
            info = transport.call("capabilities", data={"release": task.get("release"), "offline": policy["local_only"]},
                                  timeout=min(30, deadline-time.time()))
            require(eligible(info, policy), "ineligible target")
            require(info.get("cycle") == "release", "not a stable build")
            number = releases.version(info["version"])
            require(not task.get("release") or number == releases.version(task["release"]), "project version mismatch")
            info = {k: info[k] for k in ("protocol", "version", "operations", "builder", "cycles",
                                         "environment", "limit", "cents", "os", "arch", "cores", "build",
                                         "selection", "cycle") if k in info}
            unconfirmed = False
            for spec in variants(task["spec"], info, policy):
                require(still_allowed(), "grant changed during measurement")
                try:
                    budget = min(int(deadline-time.time()), info["limit"])
                    require(budget > GRACE, "probe allowance exhausted")
                    data = jobs.order(dict(task, release=info["version"], spec=validate_spec(spec),
                                           seconds=budget-GRACE, attempt=os.urandom(16).hex()))
                    probe_id = {"target": target, "id": data["id"]}
                    track(probe_id, True)
                    try:
                        sample = transport.call("measure", data=data, timeout=budget)
                    except BaseException:
                        try:
                            halt(transport, data["id"], 10)
                        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                            unconfirmed = True  # Stays on the grant for a later revoke.
                        else:
                            track(probe_id, False)
                        raise
                    track(probe_id, False)
                    sample = {k: sample[k] for k in ("activity", "active", "spec", "configured", "seconds",
                                                      "startup", "discovery", "cold", "bytes_per_frame", "version") if k in sample}
                    rows.append(score(target, spec, info, sample, policy, task["seconds"]))
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                    rejected.append([target["name"], spec["backend"], spec["devices"]])
                    if unconfirmed:
                        break
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            rejected.append([target["name"], "unavailable"])
    return {"measured": rows, "rejected": rejected, "selected": select(rows) if rows else None}


def authorize(project, sid, stage, policy):
    validate_policy(policy)
    with locked(project):
        task = current_job(project, sid, stage)
        folder = directory(project, sid, stage)
        require(not (folder / "pending.json").exists(), "reconcile the existing attempt first")
        record = folder / "dispatch.json"
        if record.exists():
            prior = read(record)
            require(prior["state"] == "cleaned" or (prior["state"] == "revoked" and not (prior.get("target") or prior.get("probes"))),
                    "clean up or revoke the prior grant first")
        grant = {"policy": policy, "key": task["key"], "state": "authorized", "id": os.urandom(16).hex()}
        write(record, grant)
        return grant


def checked(project, sid, stage, grant):
    require(grant["state"] not in ("revoked", "cleaned"), "authorization closed")
    validate_policy(grant["policy"])
    task = current_job(project, sid, stage)
    pin = releases.pinned(project)
    if pin:
        task["release"] = pin
    require(grant["key"] == task["key"], "shot changed; re-authorize")
    return task


def reserve(project, sid, stage, grant):
    folder = directory(project, sid, stage)
    record = folder / "dispatch.json"
    with locked(project):
        require(read(record) == grant and grant["state"] == "measured", "grant already used or changed")
        task = checked(project, sid, stage, grant)
        selected = grant["plan"]["selected"]
        require(selected is not None, "no eligible measured target; review the plan or choose a fallback")
        target = selected["target"]
        policy = grant["policy"]
        require(target in policy["targets"] and selected["spec"] in variants(task["spec"], selected["info"], policy),
                "target outside authorized scope")
        row = score(target, selected["spec"], selected["info"], selected["sample"], policy, task["seconds"])
        release = row["info"]["version"]
        require("release" not in task or releases.version(task["release"]) == releases.version(release),
                "project release changed after measurement")
        task.update(attempt=grant["id"], release=release, spec=row["spec"], seconds=min(task["seconds"], row["info"]["limit"]),
                    quote=dict(environment=row["info"]["environment"], cents=row["cents"], expires=policy["expires"]))
        require(not (folder / "pending.json").exists(), "another attempt is pending")
        grant.update(state="unknown", target=target, receipt=identity(jobs.order(task)),
                     reserved_cents=row["cents"], task=task)
        # One write reserves everything; resume() rebuilds pending.json from it after an interruption.
        write(record, grant)
        write(folder / "pending.json", task)
    return task


def halt(transport, identifier, seconds=45):
    """Cancel a sample and wait until the worker confirms that it stopped."""
    give_up = time.monotonic() + seconds
    state = transport.call("cancel", identifier=identifier)["state"]
    while state not in ("cancelled", "cleaned"):
        require(time.monotonic() < give_up, "sample not confirmed stopped; revoke again")
        time.sleep(.5)
        state = transport.call("status", identifier=identifier)["state"]


def check_response(grant, response):
    # Before the first acknowledgement the worker may truthfully know nothing about this order.
    unknown = response.get("order") is None and not grant.get("acknowledged")
    require(response.get("id") == grant["id"] and (unknown or response.get("order") == grant["receipt"]),
            "wrong or lost remote operation; reconcile before retry")
    return response["state"]


def submit(project, sid, stage, record, grant, task, transport):
    """Under the project lock, so that a revocation lands either before the transfer or after its receipt."""
    with locked(project, wait=60):
        require(read(record) == grant, "grant revoked before submission")
        check_attempt(project, sid, stage, task)
        response = transport.call("submit", data=jobs.order(task))
        require(response.get("order") == grant["receipt"], "wrong remote operation; reconcile before retry")
        grant["acknowledged"] = True
        write(record, grant)
    return response


def imported(project, sid, stage, grant):
    """The movie of this very attempt, when an interruption came between its import and the record."""
    path = directory(project, sid, stage) / "accepted.json"
    if not path.is_file() or read(path).get("attempt") != grant["id"]:
        return None
    verified(project, sid, stage, current_job(project, sid, stage))
    return read(path)


def finish(project, record, grant, seal):
    with locked(project, wait=60):
        require(read(record) == grant, "grant changed; reconcile before cleanup")
        grant["state"] = "accepted"
        write(record, grant)
    return {"id": grant["id"], "state": "accepted", "target": grant["target"]["name"], "seal": seal}


def close(project, sid, stage, action, connect):
    """Status and stopping an owned job must still work after expiry or creative revocation."""
    folder = directory(project, sid, stage)
    record = folder / "dispatch.json"
    grant = read(record)
    if action == "revoke":
        # Withdraw permission first: an unreachable or misconfigured target must not keep it alive.
        with locked(project, wait=60):
            grant = read(record)
            require(grant["state"] != "cleaned", "already closed")
            grant["state"] = "revoked"
            write(record, grant)
        for probe_id in list(grant.get("probes", [])):
            halt(connect(probe_id["target"]), probe_id["id"])
            with locked(project, wait=60):
                require(read(record) == grant, "authorization changed")
                grant["probes"].remove(probe_id)
                write(record, grant)
    identifier = jobs.job_id(grant["id"])
    if "target" not in grant:
        require(action in ("revoke", "status"), "no submission")
        return {"id": identifier, "state": grant["state"]}
    require(grant["target"] in grant["policy"]["targets"], "unknown target")
    response = connect(grant["target"]).call("cancel" if action == "revoke" else action, identifier=identifier)
    state = check_response(grant, response)
    if action == "cleanup" and state == "cleaned":
        with locked(project, wait=60):
            require(read(record)["id"] == identifier, "stale operation")
            grant["state"] = state
            write(record, grant)
            pending = folder / "pending.json"
            if pending.is_file() and read(pending)["attempt"] == identifier:
                # Keep a failed retake non-current, but allow a fresh grant.
                (folder / "accepted.json").unlink(missing_ok=True)
                pending.unlink()
    return {"id": identifier, "state": state}


def control(project, sid, stage, action, connect):
    if action in ("status", "cancel", "cleanup", "revoke"):
        return close(project, sid, stage, action, connect)
    folder = directory(project, sid, stage)
    record = folder / "dispatch.json"
    grant = read(record)
    identifier = jobs.job_id(grant["id"])
    if action == "resume":
        require(grant["state"] == "unknown", "nothing to reconcile")
        seal = imported(project, sid, stage, grant)
        if seal:
            return finish(project, record, grant, seal)

    task = checked(project, sid, stage, grant)
    if action in ("plan", "dispatch") and grant["state"] == "authorized":
        with locked(project, wait=60):
            require(read(record) == grant, "grant changed")
            grant["state"] = "measuring"
            write(record, grant)

        def still_allowed():
            return read(record) == grant and checked(project, sid, stage, grant)["key"] == grant["key"]

        def track(probe_id, active):
            with locked(project, wait=60):
                require(read(record) == grant, "grant changed during measurement")
                probes = grant.setdefault("probes", [])
                probes.append(probe_id) if active else probes.remove(probe_id)
                write(record, grant)

        ranking = plan(task, grant["policy"], connect, still_allowed, track)
        with locked(project, wait=60):
            require(read(record) == grant, "grant changed during measurement")
            checked(project, sid, stage, grant)
            grant.update(state="measured", plan=ranking)
            write(record, grant)
    if action == "plan":
        require(grant["state"] == "measured", "not ready; no automatic repeat probes")
        return grant["plan"]
    if action == "dispatch":
        task = reserve(project, sid, stage, grant)
        transport = connect(grant["target"])
        response = submit(project, sid, stage, record, grant, task, transport)
    else:
        require(action == "resume", "unknown action")
        task = grant["task"]
        with locked(project, wait=60):
            require(read(record) == grant, "grant changed")
            if not (folder / "pending.json").exists():
                write(folder / "pending.json", task)
        check_attempt(project, sid, stage, task)
        transport = connect(grant["target"])
        response = transport.call("status", identifier=identifier)
        if check_response(grant, response) == "absent":
            response = submit(project, sid, stage, record, grant, task, transport)  # Same ID and order.
    state = check_response(grant, response)
    again = action == "resume" and (state == "failed" or (state == "running" and response.get("stopped") is True))
    if state == "ready" or again:
        check_attempt(project, sid, stage, task)
        require(read(record) == grant, "grant revoked before execution")
        response = transport.call("run", identifier=identifier, timeout=task["seconds"] + 30, resume=again)
        state = check_response(grant, response)
        if state == "done":
            state = check_response(grant, transport.call("status", identifier=identifier))
    if state != "done":
        return {"id": identifier, "state": state}
    check_attempt(project, sid, stage, task)
    require(read(record) == grant, "grant revoked before retrieval")
    with tempfile.TemporaryFile() as archive:
        transport.call("fetch", identifier=identifier, output=archive, limit=jobs.archive_limit(task["spec"]),
                       timeout=min(task["seconds"], grant["policy"]["expires"]-time.time()))
        archive.seek(0)
        seal = jobs.accept(project, sid, stage, archive)
    return finish(project, record, grant, seal)

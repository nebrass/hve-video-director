#!/usr/bin/env python3
"""One-shot worker commands. Runtime path and spool are configured on the worker only."""

import argparse
import json
from pathlib import Path
import sys
import subprocess

from blender_shots import jobs, releases
from blender_shots.contract import require
from blender_shots.local import probe


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--blender", type=Path)
    cli.add_argument("--offline", action="store_true", help="use installed stable releases without network lookup")
    cli.add_argument("--max-seconds", type=int, default=600)
    cli.add_argument("--fixed-cents", type=int, default=0, help="operator-guaranteed all-in ceiling per job")
    action = cli.add_subparsers(dest="action", required=True)
    action.add_parser("submit")
    action.add_parser("capabilities")
    action.add_parser("measure")
    for name in ("status", "sample", "run", "fetch", "cancel", "cleanup"):
        cmd = action.add_parser(name)
        cmd.add_argument("identifier")
        if name in ("sample", "run"):
            cmd.add_argument("--resume", action="store_true")
        elif name == "cancel":
            cmd.add_argument("--confirmed-stopped", action="store_true",
                             help="recover a dead worker after checking that no render process remains")
    args = cli.parse_args()
    root = args.root.resolve()
    require(1 <= args.max_seconds <= 86400, "invalid worker time budget")
    require(args.fixed_cents >= 0, "invalid quote")
    if args.action == "capabilities":
        from blender_shots.targets import environment
        request = {} if sys.stdin.isatty() else json.loads(sys.stdin.buffer.read(1024) or b"{}")
        pin = request.get("release")
        if pin is not None:
            releases.version(pin)
        result = probe(args.blender, pin=pin, offline=args.offline or request.get("offline", False))
        require(result["selected"], result["reason"])
        return dict(environment(result["selected"]), selection=result["reason"],
                    limit=args.max_seconds, cents=args.fixed_cents)
    if args.action in ("submit", "measure"):
        request = sys.stdin.buffer.read(65537)
        require(len(request) <= 65536, "oversized request")
        data = json.loads(request)
        if args.action == "measure":
            from blender_shots.targets import measure
            jobs.validate_order(data, args.max_seconds)
            require("release" in data, "missing release selection")
            result = probe(args.blender, pin=data["release"], offline=True)
            require(result["selected"], result["reason"])
            return measure(Path(result["selected"]["path"]), data, args.max_seconds)
        require(data.get("quote", {}).get("cents", 0) == args.fixed_cents, "price mismatch")
        return jobs.receive(root, data, args.max_seconds)
    identifier = jobs.job_id(args.identifier)
    if args.action in ("sample", "run"):
        return jobs.work(root, identifier, args.blender, args.max_seconds, resume=args.resume,
                         offline=args.offline, cents=args.fixed_cents, sample=args.action == "sample")
    if args.action == "fetch":
        jobs.collect(root, identifier, sys.stdout.buffer)
        return None
    if args.action == "cancel":
        return jobs.cancel(root, identifier, stopped=args.confirmed_stopped)
    return {"status": jobs.status, "cleanup": jobs.cleanup}[args.action](root, identifier)


if __name__ == "__main__":
    try:
        response = main()
        if response is not None:
            print(json.dumps(response, sort_keys=True))
    except (ValueError, OSError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Worker failed ({type(exc).__name__}); inspect operation status locally.")

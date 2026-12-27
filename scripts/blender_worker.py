#!/usr/bin/env python3
"""One-shot worker commands. Runtime path and spool are configured on the worker only."""

import argparse
import json
from pathlib import Path
import sys
import subprocess

from blender_shots import jobs
from blender_shots.contract import require


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--blender", type=Path)
    cli.add_argument("--max-seconds", type=int, default=600)
    cli.add_argument("--fixed-cents", type=int, default=0, help="operator-guaranteed all-in ceiling per job")
    action = cli.add_subparsers(dest="action", required=True)
    action.add_parser("submit")
    action.add_parser("capabilities")
    action.add_parser("measure")
    for name in ("status", "run", "fetch", "cancel", "cleanup"):
        cmd = action.add_parser(name)
        cmd.add_argument("identifier")
        if name == "run":
            cmd.add_argument("--resume", action="store_true")
    args = cli.parse_args()
    root = args.root.resolve()
    require(1 <= args.max_seconds <= 86400, "invalid worker time budget")
    require(args.fixed_cents >= 0, "invalid quote")
    if args.action == "capabilities":
        from blender_shots.targets import environment
        require(args.blender is not None, "worker not configured")
        return dict(environment(args.blender.resolve(strict=True), args.max_seconds),
                    limit=args.max_seconds, cents=args.fixed_cents)
    if args.action in ("submit", "measure"):
        request = sys.stdin.buffer.read(65537)
        require(len(request) <= 65536, "oversized request")
        data = json.loads(request)
        if args.action == "measure":
            from blender_shots.targets import measure
            require(args.blender is not None, "worker not configured")
            return measure(args.blender.resolve(strict=True), data, args.max_seconds)
        require(data.get("quote", {}).get("cents", 0) == args.fixed_cents, "price mismatch")
        return jobs.receive(root, data, args.max_seconds)
    identifier = jobs.job_id(args.identifier)
    if args.action == "run":
        require(args.blender is not None, "configure the worker's own Blender path")
        return jobs.work(root, identifier, args.blender.resolve(strict=True), args.max_seconds,
                         resume=args.resume, cents=args.fixed_cents)
    if args.action == "fetch":
        jobs.collect(root, identifier, sys.stdout.buffer)
        return None
    return {"status": jobs.status, "cancel": jobs.cancel, "cleanup": jobs.cleanup}[args.action](root, identifier)


if __name__ == "__main__":
    try:
        response = main()
        if response is not None:
            print(json.dumps(response, sort_keys=True))
    except (ValueError, OSError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Worker failed ({type(exc).__name__}); inspect operation status locally.")

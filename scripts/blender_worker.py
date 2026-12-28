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
    cli.add_argument("--offline", action="store_true", help="use installed stable releases without network lookup")
    cli.add_argument("--max-seconds", type=int, default=600)
    action = cli.add_subparsers(dest="action", required=True)
    action.add_parser("submit")
    for name in ("status", "run", "fetch", "cancel", "cleanup"):
        cmd = action.add_parser(name)
        cmd.add_argument("identifier")
        if name == "run":
            cmd.add_argument("--resume", action="store_true")
    args = cli.parse_args()
    root = args.root.resolve()
    require(1 <= args.max_seconds <= 86400, "invalid worker time budget")
    if args.action == "submit":
        request = sys.stdin.buffer.read(65537)
        require(len(request) <= 65536, "oversized request")
        return jobs.receive(root, json.loads(request), args.max_seconds)
    identifier = jobs.job_id(args.identifier)
    if args.action == "run":
        return jobs.work(root, identifier, args.blender, args.max_seconds, resume=args.resume, offline=args.offline)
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

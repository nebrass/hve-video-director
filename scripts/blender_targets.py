#!/usr/bin/env python3
"""Plan, dispatch and reconcile one explicitly authorized illustration job."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import zipfile

from blender_shots.targets import Transport, authorize, control


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--stage", choices=("draft", "final"), required=True)
    parser.add_argument("--blender", type=Path, help="local executable; not needed for SSH targets")
    parser.add_argument("--spool", type=Path, help="independent process worker root")
    parser.add_argument("shot")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("authorize").add_argument("--confirmed", action="store_true", required=True)
    for name in ("plan", "dispatch", "resume", "cancel", "status", "cleanup", "revoke"):
        commands.add_parser(name)
    args = parser.parse_args()
    project = args.project_dir.resolve(strict=True)
    if args.action == "authorize":
        return authorize(project, args.shot, args.stage, json.load(sys.stdin))

    def connect(target):
        return Transport(target, project, args.blender, args.spool)

    return control(project, args.shot, args.stage, args.action, connect)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), sort_keys=True))
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, zipfile.BadZipFile,
            subprocess.SubprocessError) as exc:
        sys.exit(f"Target unavailable ({type(exc).__name__}); check status before retry. "
                 "Submission, cancellation and cost are unconfirmed until reconciled.")

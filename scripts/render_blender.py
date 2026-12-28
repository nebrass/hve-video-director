#!/usr/bin/env python3
"""Optional illustration producer. Run from the installed director, not the source repo."""

import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

from blender_shots.contract import decide, decision, require, verified


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("release").add_argument("--platform", choices=(
        "linux-x64.tar.xz", "macos-arm64.dmg", "macos-x64.dmg", "windows-x64.zip", "windows-arm64.zip"))
    for name in ("enable", "decline", "approve"):
        actions.add_parser(name).add_argument("--confirmed", action="store_true", required=True)
    for name in ("probe", "render", "sample", "check", "export", "import", "retire"):
        cmd = actions.add_parser(name)
        if name != "probe":
            cmd.add_argument("shot")
            cmd.add_argument("--stage", choices=("draft", "final"), required=True)
        if name == "export":
            cmd.add_argument("--confirmed-transfer", action="store_true", required=True)
            cmd.add_argument("--resume", action="store_true")
        elif name == "import":
            cmd.add_argument("archive", type=Path)
        elif name == "retire":
            cmd.add_argument("identifier")
            cmd.add_argument("--confirmed-stopped", action="store_true", required=True)
        elif name != "check":
            cmd.add_argument("--blender")
            cmd.add_argument("--offline", action="store_true", help="skip public release metadata")
    args = parser.parse_args()
    project = args.project_dir.resolve(strict=True)
    require(project.is_dir(), "expected a workspace")
    if args.action in ("enable", "decline"):
        choice = "enabled" if args.action == "enable" else "declined"
        decide(project, choice)
        return {"choice": choice}
    if args.action == "retire":
        from blender_shots.jobs import retire
        return retire(project, args.shot, args.stage, args.identifier)
    require(decision(project)["choice"] in ("enabled", "approved"), "Blender not enabled")
    from blender_shots import releases
    from blender_shots.local import bound, current_job, probe, render
    if args.action == "release":
        release = releases.pinned(project) or releases.latest()
        return releases.archive(release.removesuffix(" LTS"), args.platform) if args.platform else {"version": release}
    if args.action == "approve":
        decide(project, "approved", json.load(sys.stdin), bound(project))
        return {"approved": sorted(decision(project)["shots"])}
    if args.action == "probe":
        return probe(args.blender, pin=releases.pinned(project), offline=args.offline)
    if args.action in ("export", "import"):
        from blender_shots import jobs
        if args.action == "export":
            return jobs.export(project, args.shot, args.stage, retry=args.resume)
        return jobs.accept(project, args.shot, args.stage, args.archive)
    if args.action == "check":
        task = current_job(project, args.shot, args.stage)
        return {"verified": verified(project, args.shot, args.stage, task)}
    return render(project, args.shot, args.stage, args.blender, args.action == "sample", offline=args.offline)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), sort_keys=True))
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, zipfile.BadZipFile,
            subprocess.SubprocessError) as error:
        sys.exit(f"Blender: {error}")

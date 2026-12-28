#!/usr/bin/env python3
"""Check registry paths in runtime order or install a fresh, project-only pin."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LOCAL = Path(".hve-ecosystem")


def references():
    text = (ROOT / "compat/ecosystem.md").read_text(encoding="utf-8")
    registry = text.split("\n## Capability registry\n", 1)[1].split("\n## ", 1)[0]
    for row in registry.splitlines():
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        if len(cells) != 5 or not re.fullmatch(r"`[A-Z][A-Z0-9_]+`", cells[0]):
            continue
        symbol, owner = (cell.strip("`") for cell in cells[:2])
        paths = re.findall(r"`([^`]+)`", cells[2])
        template = paths[0]
        if "<" in template:
            folder, _, name = template.rpartition("/")
            for stem in paths[1:]:
                yield symbol, owner, Path(folder) / (stem + name.split(">")[-1])
        else:
            yield symbol, owner, Path(template)


def pin_identity():
    """Every commit a restored set comes from; a set made from any other is stale."""
    pin = json.loads((ROOT / "compat/ecosystem-pin.json").read_text(encoding="utf-8"))
    newer = sorted(pin.get("skill_refs", {}).items())
    return "\n".join([pin["ref"], *(f"{name} {ref}" for name, ref in newer)])


def project_pin_matches(home):
    marker = home / ".hve-pin"
    try:
        return (not home.is_symlink() and not marker.is_symlink() and marker.is_file()
                and marker.read_text(encoding="ascii").strip() == pin_identity())
    except (OSError, UnicodeError):
        return False


def probe(homes):
    missing, shadows = set(), set()
    count = 0
    if len(homes) == 1 and homes[0].name == LOCAL.name and not project_pin_matches(homes[0]):
        return "project companion marker does not match the verified pin; inspect and move it aside"
    owners = {}
    for symbol, owner, path in references():
        count += 1
        if owner not in owners:
            owners[owner] = [d / owner for d in homes if (d / owner / "SKILL.md").is_file()]
        candidates = owners[owner]
        if candidates and (candidates[0] / path).is_file() and (candidates[0] / path).stat().st_size:
            continue
        missing.add(f"{owner}:{symbol}")
        for candidate in candidates[1:]:
            if (candidate / path).is_file():
                shadows.add(f"{candidates[0]} shadows {candidate}")
                break
    if not count:
        raise ValueError("empty capability registry")
    if missing:
        return "missing " + ", ".join(sorted(missing)) + "".join("; " + s for s in sorted(shadows))
    return f"ready: {count} registered files resolve"


def recover():
    if LOCAL.exists() or LOCAL.is_symlink():
        sys.exit(f"Refusing to replace {LOCAL}; inspect and move it aside first.")
    with tempfile.TemporaryDirectory(dir=".") as tmp:
        dest = Path(tmp) / "skills"
        subprocess.run([sys.executable, str(ROOT / "test/install_ecosystem.py"),
                        "--pinned", "--dest", str(dest)], check=True)
        result = probe([dest])
        if not result.startswith("ready:"):
            sys.exit(result)
        (dest / ".hve-pin").write_text(pin_identity() + "\n", encoding="ascii")
        dest.rename(LOCAL)
        print(f"{LOCAL}: {result}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--homes", nargs="+", type=Path, help="canonical homes in search order")
    action.add_argument("--verify-project", type=Path, help="verify a project companion marker before use")
    action.add_argument("--recover", action="store_true", help="download the pin into a new .hve-ecosystem")
    args = parser.parse_args()
    if args.recover:
        recover()
    elif args.verify_project:
        if not project_pin_matches(args.verify_project / LOCAL):
            sys.exit(f"Project companions do not match the verified pin. Inspect {LOCAL}, move it "
                     "aside, then restore the pinned companions again.")
    else:
        print(probe(args.homes))

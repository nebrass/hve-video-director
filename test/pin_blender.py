"""Maintainer-only: regenerate provenance from two independently reviewed source trees."""

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "compat/blender"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source(folder, repo, ref, used, files):
    notice = repo.split("/")[0] + ".LICENSE"
    hashes = {name: sha(folder / name) for name in ["LICENSE", *files]}
    if hashes["LICENSE"] != sha(DEST / notice):
        raise ValueError(f"review and retain the full {repo} notice before refreshing")
    return dict(repository=repo, revision=ref, notice=notice, adaptation=used, files=hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("execution", type=Path)
    parser.add_argument("camera", type=Path)
    args = parser.parse_args()
    sources = [
        source(args.execution, "EL4CTEO/blender-skills", "d26a1324ab74b5e1b952b1f7d5e776231d3aae8e",
               "studio.py, build.py, local.py: factory launcher, disk lights, explicit devices, "
               "evaluated bounds via Blender projection, complete failure list, per-frame atomic writes.", [
                   "skills/blender-core/scripts/run_in_blender.py", "shared/_bpyx.py",
                   "skills/blender-camera-framing/scripts/camera_frame.py",
                   "skills/blender-lighting-lookdev/scripts/turntable.py",
                   "skills/blender-rendering/scripts/render_batch.py"]),
        source(args.camera, "DisturbedMediaGroup/claude-animation-skill", "f7db48fb1ff26da363f0f3359834bf2d35915e32",
               "camera.py: horizontal sensor framing, pivot/dolly hierarchy, parallax-to-hero "
               "and staggered explosion scaled to the slot. Native key insertion, no legacy F-curves.", [
                   "references/camera-moves.md", "references/cinematography.md", "references/motion-principles.md",
                   "scripts/anim_lib.py", "scripts/recipes/hero_reveal.py", "scripts/recipes/exploded_view.py"]),
    ]
    adapters = {name: sha(ROOT / "scripts/blender_shots" / name)
                for name in ("camera.py", "build.py", "studio.py", "local.py", "contract.py", "releases.py")}
    (DEST / "sources.json").write_text(json.dumps(dict(version=1, sources=sources, adapters=adapters),
                                                  indent=2, sort_keys=True) + "\n", encoding="utf-8")

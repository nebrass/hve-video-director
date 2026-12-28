#!/usr/bin/env python3
"""Run the pinned companion scripts against a real HyperFrames CLI, on a small real film.

The companions are pinned to a commit and the CLI is released almost daily. In CLI 0.9.22
the player's seek became asynchronous, and the pinned transition check began failing
correct films. Every test here stayed green, because none of them runs those scripts: the
next film found it seven weeks later.

This builds a nine-second film with a video clip on one side of each of two transitions,
and asks four questions of the scripts Phase 4 runs:

  1. does the transition check pass transitions that are correct by construction?
  2. does it still fail when the ledger says the opposite of what the film does?
  3. does the CLI's own `check` pass the film?
  4. does the animation map see the transition move?

The clips are the point. The old check passed the same film without them.

    python3 test/verify_film_checks.py                # the version recorded in the pin file
    python3 test/verify_film_checks.py --cli latest   # what the nightly job runs

It needs npm, node, ffmpeg and the network, and downloads the CLI's own browser when that is
missing, so it is not part of `test/run.sh`.
Exit 0: all four hold. Exit 1: one does not. Exit 2: the film could not be set up, which
says nothing about the companions.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCENE_SECONDS = 3
SCENES = ("clip-out", "plain", "clip-in")


def recorded_cli():
    pin = json.loads((ROOT / "compat" / "ecosystem-pin.json").read_text(encoding="utf-8"))
    return pin["cli"]["version"]


def gsap_tag():
    pin = json.loads((ROOT / "gsap-pin.json").read_text(encoding="utf-8"))
    return (f'<script src="{pin["url"].format(version=pin["version"])}" '
            f'integrity="{pin["integrity"]}" crossorigin="{pin["crossorigin"]}"></script>')


def scene(name):
    key = f"scene-{name}"
    media = ""
    if name.startswith("clip"):
        media = (f'<video id="{key}-video" src="public/clip.mp4" data-start="0" '
                 f'data-duration="{SCENE_SECONDS}" data-media-start="0" data-track-index="0" '
                 'muted playsinline></video>')
    return f"""<template id="{key}-template">
  <div data-composition-id="{key}" data-width="1920" data-height="1080" lang="en" dir="ltr">
    {media}<h1>Scene {name}</h1>
    <style>
      [data-composition-id="{key}"]{{position:absolute;inset:0;overflow:hidden;background:#101418;color:#fff}}
      [data-composition-id="{key}"] video{{position:absolute;inset:0;width:1920px;height:1080px}}
      [data-composition-id="{key}"] h1{{position:absolute;left:120px;top:120px;margin:0;padding:24px 40px;font:700 96px sans-serif;background:#101418}}
    </style>
    {gsap_tag()}
    <script>
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo('[data-composition-id="{key}"] h1', {{ x: 0 }}, {{ x: 60, duration: {SCENE_SECONDS}, ease: "none" }}, 0);
      window.__timelines["{key}"] = tl;
    </script>
  </div>
</template>
"""


def ledger(direction=1):
    side = {"axis": "z", "dir": direction}
    return {"fps": 30, "seams": [
        {"id": f"{SCENES[i]} to {SCENES[i + 1]}", "cut": SCENE_SECONDS * (i + 1),
         "technique": "zoom-through",
         "exit": {"selector": f"#slot-{i}", "dur": 0.2, **side},
         "entry": {"selector": f"#slot-{i + 1}", "dur": 0.5, **side}}
        for i in range(len(SCENES) - 1)
    ]}


def write_film(film):
    (film / "scenes").mkdir(parents=True)
    (film / "public").mkdir()
    slots = []
    for i, name in enumerate(SCENES):
        (film / "scenes" / f"{i:02d}-{name}.html").write_text(scene(name), encoding="utf-8")
        slots.append(
            f'<div id="slot-{i}" class="slot" data-composition-id="scene-{name}" '
            f'data-composition-src="scenes/{i:02d}-{name}.html" data-start="{i * SCENE_SECONDS}" '
            f'data-duration="{SCENE_SECONDS}" data-track-index="{1 + i % 2}"></div>'
        )
    newline = "\n    "
    (film / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en" dir="ltr">
<head>
  <meta charset="utf-8">
  <title>Companion check film</title>
  <style>
    html, body {{ margin: 0; background: #101418; }}
    #root {{ position: relative; width: 1920px; height: 1080px; overflow: hidden; background: #101418; }}
    .slot {{ position: absolute; inset: 0; }}
  </style>
</head>
<body>
  <div id="root" data-composition-id="main" data-width="1920" data-height="1080" data-start="0" data-duration="{SCENE_SECONDS * len(SCENES)}">
    {newline.join(slots)}
  </div>
  {gsap_tag()}
  <script>
    window.__timelines = window.__timelines || {{}};
    const tl = gsap.timeline({{ paused: true }});
    // <seams:auto>
    // </seams:auto>
    window.__timelines["main"] = tl;
  </script>
</body>
</html>
""", encoding="utf-8")
    (film / "ledger.json").write_text(json.dumps(ledger(), indent=2), encoding="utf-8")
    (film / "package.json").write_text('{"private": true}\n', encoding="utf-8")


def run(argv, cwd, timeout=240, **env):
    """Run one command and return (exit code, all output)."""
    argv = [shutil.which(argv[0]) or argv[0], *map(str, argv[1:])]
    settings = {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "HYPERFRAMES_NO_UPDATE_CHECK": "1", **env}
    try:
        done = subprocess.run(argv, cwd=cwd, env=settings, timeout=timeout, text=True,
                              encoding="utf-8", errors="replace",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, str(error)


def set_up(film, companions, cli):
    """Write the film and its clip, install one CLI and its browser, and stamp the seams."""
    write_film(film)
    steps = (
        # The frame rate and keyframe spacing scripts/stitch_clip.py gives every real clip.
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
         f"testsrc2=size=1920x1080:rate=30:duration={SCENE_SECONDS}", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", "-g", "30", "-keyint_min", "30", "-movflags", "+faststart",
         "public/clip.mp4"],
        # A copy in the film's folder is the one every `npx hyperframes` there runs,
        # including the one the transition check starts for itself.
        ["npm", "install", "--prefix", film, "--save-exact", "--no-audit", "--no-fund",
         "--ignore-scripts", f"hyperframes@{cli}"],
        # The animation map renders only with the browser the CLI manages itself.
        ["npx", "hyperframes", "browser", "ensure"],
        ["node", companions / "motion-doctrine" / "scripts" / "seam-stamp.mjs",
         "--ledger", "ledger.json", "--write", "index.html"],
    )
    for step in steps:
        code, output = run(step, film)
        if code != 0:
            raise RuntimeError(f"{step[0]} failed ({code}):\n{output[-2000:]}")
    # The transition check looks for a browser elsewhere, so give both the same one.
    code, output = run(["npx", "hyperframes", "browser", "path"], film)
    browser = output.strip().splitlines()[-1] if output.strip() else ""
    if code != 0 or not Path(browser).is_file():
        raise RuntimeError(f"the CLI named no browser ({code}):\n{output[-2000:]}")
    os.environ.setdefault("CHROME_PATH", browser)
    installed = film / "node_modules" / "hyperframes" / "package.json"
    return json.loads(installed.read_text(encoding="utf-8"))["version"]


def transition_moves(film):
    """True when the animation map measured the first scene growing at its cut."""
    report = film / ".hyperframes" / "anim-map" / "animation-map.json"
    if not report.is_file():
        return False
    for tween in json.loads(report.read_text(encoding="utf-8")).get("tweens", []):
        if tween.get("selector") == "#slot-0" and "scale" in tween.get("props", []):
            widths = [box["w"] for box in tween.get("bboxes", [])]
            return len(set(widths)) > 1
    return False


def questions(film, companions, version):
    gate = companions / "motion-doctrine" / "scripts" / "seam-gate.mjs"
    verify = ["node", gate, "verify", "--project", ".", "--ledger"]

    code, output = run([*verify, "ledger.json"], film)
    yield "the transition check passes correct transitions beside a clip", code == 0, output

    (film / "reversed.json").write_text(json.dumps(ledger(-1)), encoding="utf-8")
    code, output = run([*verify, "reversed.json"], film)
    # A gate that cannot start also exits nonzero; only a measured direction counts.
    yield ("the transition check fails a ledger the film contradicts",
           code == 1 and "exit-direction" in output and "entry-direction" in output, output)

    code, output = run(["npx", "hyperframes", "check", ".", "--samples", "9"], film)
    yield "the CLI's own check passes", code == 0, output

    script = companions / "hyperframes-animation" / "scripts" / "animation-map.mjs"
    code, output = run(["node", script, ".", "--out", ".hyperframes/anim-map"], film,
                       HYPERFRAMES_SKILL_BOOTSTRAP_DEPS="1", HYPERFRAMES_SKILL_PKG_VERSION=version)
    yield "the animation map sees the transition move", code == 0 and transition_moves(film), output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cli", default=None, help="HyperFrames version or tag (default: the recorded one)")
    parser.add_argument("--companions", type=Path, default=ROOT / ".agents" / "skills",
                        help="where test/install_ecosystem.py put the companions")
    args = parser.parse_args(argv)
    companions = args.companions.resolve()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        film = Path(tmp).resolve() / "film"
        try:
            version = set_up(film, companions, args.cli or recorded_cli())
        except (RuntimeError, OSError, ValueError, KeyError) as error:
            print(f"SETUP FAILED: {error}", file=sys.stderr)
            return 2
        print(f"HyperFrames CLI {version}, companions from {companions}", flush=True)
        failed = 0
        for question, holds, output in questions(film, companions, version):
            print(f"{'ok  ' if holds else 'FAIL'} {question}", flush=True)
            if not holds:
                failed += 1
                print("\n".join(f"     {line}" for line in output.strip().splitlines()[-40:]), flush=True)
    if failed:
        print(f"\nCLI {version} and the pinned companions no longer agree ({failed} of 4).", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Build the synthetic evidence study in a NEW scratch directory. Not a production run."""

import argparse
import base64
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from unit import research_cases as cases


ROOT = Path(__file__).resolve().parents[1]
SCENES = ROOT / "templates/evidence"
SHOTS = [
    ("flow", 7, "The API asks for a value. The cache finds zero. Lookup schedules an audit and returns zero."),
    ("code", 7, "The merged change checks for a missing value. A cached zero skips the store. Deployment is unconfirmed."),
    ("comparison", 8, "In April load tests, P ninety-five fell from a hundred twenty to eighty-four milliseconds. The target is sixty."),
    ("decision", 9, "Approve a one-region pilot. Budget for monitoring. Check the twenty-four millisecond gap before expanding."),
]
FPS = 30


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def speech(folder, name, text, duration):
    with tempfile.TemporaryDirectory() as tmp:
        if shutil.which("say"):
            raw = Path(tmp) / "line.aiff"
            run("say", "-v", "Samantha", "-r", "186", "-o", raw, text)
        else:
            raw = Path(tmp) / "line.wav"
            run("espeak-ng", "-s", "180", "-w", raw, text)
        length = float(run("ffprobe", "-v", "error", "-show_entries", "format=duration",
                           "-of", "csv=p=0", raw, capture_output=True).stdout)
        if length > duration - .35:
            raise ValueError(f"{name}: speech overrun ({length:.2f}s)")
        run("ffmpeg", "-loglevel", "error", "-i", raw, "-af", "adelay=300:all=1,apad",
            "-t", str(duration), "-ar", "48000", folder / f"{name}.wav")


def build(project, gsap, narrate):
    pin = json.loads((ROOT / "gsap-pin.json").read_text())
    sri = "sha384-" + base64.b64encode(hashlib.sha384(gsap.read_bytes()).digest()).decode()
    if sri != pin["integrity"]:
        raise ValueError("GSAP does not match gsap-pin.json")
    project.mkdir()
    scenes = project / "scenes"
    scenes.mkdir()
    assets = project / "assets"
    assets.mkdir()
    shutil.copyfile(gsap, assets / "gsap.min.js")
    theme = (SCENES / "theme.css").read_text(encoding="utf-8")
    time, hosts, tweens, samples = 0, [], [], []
    for i, (name, duration, text) in enumerate(SHOTS):
        shutil.copyfile(SCENES / f"{name}.html", scenes / f"{name}.html")
        window = duration + (.4 if i < len(SHOTS)-1 else 0)
        hosts.append(f'<div class="clip" id="host-{name}" data-composition-id="{name}" '
                     f'data-composition-src="scenes/{name}.html" data-start="{time}" '
                     f'data-duration="{window}" data-track-index="{i+1}" '
                     'data-width="1920" data-height="1080"></div>')
        if i:
            previous = SHOTS[i-1][0]
            tweens.append(f'tl.to("#host-{previous}", {{opacity:0,duration:0.19,ease:"sine.in"}}, {time});')
            tweens.append(f'tl.fromTo("#host-{name}", {{opacity:0}}, '
                          f'{{opacity:1,duration:0.24,ease:"sine.out"}}, {time+.16});')
        if narrate:
            speech(assets, name, text, duration)
            hosts.append(f'<audio class="clip" id="speech-{name}" data-track-index="0" '
                         f'data-start="{time}" data-duration="{duration}" src="assets/{name}.wav"></audio>')
        samples.extend([time + .6, time + duration/2, time + duration - .1, time + duration + .2])
        time += duration
    samples[-1] = time - 1/FPS
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Cache study / synthetic proof</title>
<style>
html,body {{ margin:0; background:#0b1c29; }}
#root,.clip {{ position:absolute; inset:0; }}
{theme}
</style>
<script src="assets/gsap.min.js" integrity="{sri}" crossorigin="anonymous"></script></head>
<body><div id="root" data-composition-id="study" data-start="0" data-duration="{time}"
data-width="1920" data-height="1080">
{chr(10).join(hosts)}
</div><script>
window.__timelines = window.__timelines || {{}};
const tl = gsap.timeline({{paused:true}});
{chr(10).join(tweens)}
window.__timelines.study = tl;
</script></body></html>"""
    (project / "index.html").write_text(html, encoding="utf-8")
    return samples


def render(project, samples, narrate):
    run("hyperframes", "lint", cwd=project)
    run("hyperframes", "check", "--at", ",".join(f"{t:.3f}" for t in samples), cwd=project)
    run("hyperframes", "render", "--strict", "--quality", "draft", "--fps", str(FPS),
        "--workers", "2", "-o", "preview.mp4", cwd=project)
    movie = project / "preview.mp4"
    data = json.loads(run("ffprobe", "-v", "error", "-show_streams", "-of", "json", movie,
                          capture_output=True).stdout)
    tracks = {track["codec_type"]: track for track in data["streams"]}
    length = sum(s[1] for s in SHOTS)
    video = tracks["video"]
    if (int(video["nb_frames"]) != FPS * length or (video["width"], video["height"]) != (1920, 1080)
            or (narrate and abs(float(tracks["audio"]["duration"]) - length) > 1/FPS)):
        raise ValueError("unexpected proof stream dimensions, frame count or audio timing")
    selection = "+".join(f"eq(n\\,{round(t*FPS)})" for t in samples)
    run("ffmpeg", "-loglevel", "error", "-i", movie, "-vf",
        f"select={selection},scale=480:270,tile=4x4:padding=3:color=white",
        "-frames:v", "1", project / "contact.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--gsap", type=Path, required=True)
    parser.add_argument("--narrate", action="store_true", help="macOS say or espeak-ng; test voice only")
    parser.add_argument("--render", action="store_true")
    args = parser.parse_args()
    args.directory.mkdir()
    for case in (cases.engineering, cases.executive, cases.sprint):
        inputs = args.directory / case.__name__ / "source"
        inputs.mkdir(parents=True)
        workspace = inputs.parent / "outline"
        workspace.mkdir()
        record = cases.build(case, inputs, workspace)
        for command in ("update", "check"):
            run(sys.executable, "-B", ROOT / "scripts/research.py", "--source-dir", inputs,
                "--project-dir", workspace, command, input=json.dumps(record), text=True)
        for command in ("keys-audit", "vo-budget"):
            report = json.loads(run(sys.executable, "-B", ROOT / "scripts/validate_brief.py",
                                    "--project-dir", workspace, command, "--json", capture_output=True).stdout)
            if report.get("finding_count", 0) or report["errors"]:
                raise ValueError(f"{case.__name__}: {command} reported findings: {report}")
    project = args.directory / "proof"
    samples = build(project, args.gsap, args.narrate)
    if args.render:
        render(project, samples, args.narrate)
    print(project)

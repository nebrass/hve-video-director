#!/usr/bin/env python3
"""Synthetic integration proof; never creates any production consent or phase stamp."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from blender_shots.contract import builder, make_spec, read, safe_rectangle, write
from blender_shots.local import execute, invoke, validate_audit
from capture_screen import validate_clip_contract
from stitch_clip import sequence_command


def shot(preset, backend, count=102):
    return make_spec(
        {"canvas": "1920x1080", "frames": count, "start": 0, "end": 3},
        dict(preset=preset, safe_pixels=[100, 95, 1290, 960], fps=30, seed=7,
             accent="56dec3", samples=12, backend=backend, devices=[], seconds=600,
             move="arc" if preset == "dashboard" else "exploded"), "final")


def proof(exe, base, backend):
    for w, h in ((1920, 1080), (1080, 1920)):
        spec = shot("dashboard", backend, 90)
        spec.update(width=w, height=h, safe=safe_rectangle([0, 0, w*7//10, h*85//100], w, h))
        for action in ("intrusion", "audit"):
            report = invoke(exe, base / f"{w}-{action}", dict(action=action, spec=spec, numbers=[]), 90)
            assert len(report["samples"]) == 90
            if action == "audit":
                validate_audit(report, spec)
            else:
                assert report["failures"] and not report["passed"]
                assert all(1 < f["frame"] < 90 for f in report["failures"])
                assert any("right" in f["edges"] for f in report["failures"])
    for preset, count in (("architecture", 102), ("dashboard", 90)):
        spec = shot(preset, backend, count)
        folder = base / "private" / preset
        report = execute(exe, folder, spec, 600)
        if preset == "architecture":
            samples = report["samples"]
            assert samples[0]["parts"] != samples[65]["parts"]
        write(folder / "proof.json", dict(builder=builder(), sources=read(ROOT / "compat/blender/sources.json"),
                                         preset=preset, frames=count, version=report["version"],
                                         seconds=sum(report["frame_seconds"]), audit="response.json"))
        clip = base / "film" / f"{preset}.mp4"
        subprocess.run(sequence_command(folder, clip, 30, count), check=True)
        validate_clip_contract(clip, count/30)


def panel(name, length, footage):
    if name == "architecture":
        title, copy = "Inside the stack", "Three layers.<br>One request."
        entry = ""
    else:
        title, copy = "Read the result", "Cache hit.<br>Returned: 0."
        entry = 'tl.fromTo("#dashboard-art aside",{opacity:0},{opacity:1,duration:.32},.42);'
    if footage:
        art = (f'<video id="{name}-video" muted playsinline src="{name}.mp4" data-start="0" '
               f'data-duration="{length}" data-track-index="0" data-media-start="0"></video>')
        motion = ""
    else:
        labels = ("Gateway", "Service", "Cache") if name == "architecture" else ("Cache hit", "Returned: 0")
        art = '<div class="stack">' + "".join(f"<div>{label}</div>" for label in labels) + "</div>"
        motion = f'tl.fromTo("#{name}-art .stack div",{{x:-80,opacity:0}},{{x:0,opacity:1,duration:.55,stagger:.35}},.22);'
    return f"""<template id="{name}-template">
    <div data-composition-id="{name}" data-width="1920" data-height="1080">
      <section id="{name}-art" class="plate">
        {art}
        <aside><strong>{title}</strong><p>{copy}</p><small>ILLUSTRATION</small></aside>
      </section>
    </div>
    <script>
      const tl=gsap.timeline({{paused:true}});
      {motion}
      {entry}
      tl.fromTo("#{name}-art p",{{opacity:0,y:22}},{{opacity:1,y:0,ease:"power2.out",duration:.6}},.32);
      window.__timelines["{name}"]=tl;
    </script></template>"""


def compose(folder, gsap, footage):
    sha = "sha384-" + base64.b64encode(hashlib.sha384(gsap.read_bytes()).digest()).decode()
    if sha != read(ROOT / "gsap-pin.json")["integrity"]:
        raise ValueError("wrong GSAP integrity")
    shutil.copyfile(gsap, folder / "gsap.min.js")
    evidence = ROOT / "templates/evidence"
    flow = (evidence / "flow.html").read_text(encoding="utf-8")
    for a, b in (("API", "Gateway"), ("lookup", "service"), ("Audit task", "Storage"),
                 ("async", "miss only"), ("scheduled, not awaited", "storage only on a miss"),
                 ("schedules an audit", "skips storage"), ("&nbsp; 01", "&nbsp; 02")):
        flow = flow.replace(a, b)
    scenes = folder / "scenes"
    scenes.mkdir(exist_ok=True)
    (scenes / "flow.html").write_text(flow, encoding="utf-8")
    hosts = []
    for lane, (name, start, length) in enumerate((("architecture", 0, 3.4), ("flow", 3, 6.4), ("dashboard", 9, 3)), 1):
        if name != "flow":
            (scenes / f"{name}.html").write_text(panel(name, length, footage), encoding="utf-8")
        hosts.append(f'<div class="clip" id="h-{name}" data-composition-id="{name}" data-composition-src="scenes/{name}.html" '
                     f'data-start="{start}" data-duration="{length}" data-width="1920" data-height="1080" '
                     f'data-track-index="{lane}"></div>')
    html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Fictional cache</title>
    <style>{(evidence / "theme.css").read_text()}
    body{{margin:0;background:#0b1c29}}
    #root,.clip,.plate,video{{position:absolute;inset:0;width:100%;height:100%}}
    .plate{{background:#0b1c29;color:white;font:42px system-ui}}
    .plate aside{{position:absolute;left:1290px;top:370px;width:540px}}
    .plate strong{{color:#74efd9}} .plate p{{font-size:72px;line-height:1.1;margin:32px 0}}
    .plate small{{font:30px ui-monospace,monospace;color:#ffe0ac}}
    .stack{{position:absolute;left:250px;top:255px;width:740px;text-align:center}}
    .stack div{{padding:43px;background:#193c50;margin:20px;border-radius:26px}}
    </style><script src="gsap.min.js" integrity="{sha}" crossorigin="anonymous"></script></head>
    <body><div id="root" data-composition-id="cache" data-start="0" data-duration="12"
    data-width="1920" data-height="1080">{''.join(hosts)}</div>
    <script>window.__timelines=window.__timelines||{{}};
    const tl=gsap.timeline({{paused:true}});
    tl.fromTo("#h-flow",{{opacity:0}},{{opacity:1,duration:.4}},3);
    tl.fromTo("#h-dashboard",{{opacity:0}},{{opacity:1,duration:.4}},9);
    window.__timelines.cache=tl;</script></body></html>"""
    (folder / "index.html").write_text(html, encoding="utf-8")
    times = [0.6, 1.5, 2.95, 3.2, 3.6, 6, 8.95, 9.2, 9.6, 10.5, 11.6, 11.96]
    for args in (["lint"], ["check", "--at", ",".join(map(str, times))],
                 ["render", "--strict", "--fps", "30", "--workers", "2", "-o", "preview.mp4"]):
        subprocess.run(["hyperframes", *args], cwd=folder, check=True)
    select = "+".join(f"eq(n\\,{round(n*30)})" for n in times)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "preview.mp4", "-vf",
                    f"select={select},scale=480:270,tile=4x3", "-frames:v", "1", "contact.png"],
                   check=True, cwd=folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--gsap", type=Path, required=True)
    parser.add_argument("--blender", type=Path)
    parser.add_argument("--backend", choices=["CPU", "EEVEE"], default="CPU")
    args = parser.parse_args()
    args.base.mkdir()
    (args.base / "flat").mkdir()
    compose(args.base / "flat", args.gsap, False)
    if args.blender:
        (args.base / "film").mkdir()
        proof(args.blender.resolve(strict=True), args.base, args.backend)
        compose(args.base / "film", args.gsap, True)

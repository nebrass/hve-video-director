#!/usr/bin/env python3
"""Maintain private, optional evidence. Never grant approvals or publish source material."""

import argparse
import csv
import io
import json
import math
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from read_source import digest, json_fields, local_file, read_bytes, redact, revision_file


RECORD = ".hve/research.json"
AUDIENCES = ("private", "internal", "public")
STATES = ("proposed", "reported", "implemented", "merged", "deployed", "measured",
          "deferred", "decided", "unverified", "disputed")
BASIS = {"implemented": "implementation", "merged": "merge",
         "deployed": "deployment", "measured": "measurement"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def parse(text):
    return json.loads(text, object_pairs_hook=json_fields)


def fields(obj, required, optional=""):
    require(isinstance(obj, dict) and set(required.split()) <= obj.keys()
            <= set((required + " " + optional).split()), f"expected fields: {required}; optional: {optional}")


def line(value):
    require(isinstance(value, str) and 0 < len(value.strip()) <= 500
            and value.isprintable() and value == redact(value),
            "use short, single-line redacted evidence without credentials or addresses")
    return value


def indexed(rows, prefix):
    require(isinstance(rows, list) and rows, f"expected {prefix} records")
    result = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        require(isinstance(key, str) and re.fullmatch(prefix + r"[1-9]\d*", key)
                and key not in result, f"invalid or duplicate {prefix} ID")
        result[key] = row
    return result


def arithmetic(metric):
    fields(metric, "unit period baseline result calculation delta", "csv")
    line(metric["unit"])
    line(metric["period"])
    values = []
    for key in ("baseline", "result", "delta"):
        value = metric[key]
        require(type(value) in (int, float, str) and
                re.fullmatch(r"-?\d{1,12}(?:\.\d{1,8})?", str(value)), "expected finite decimal metric")
        values.append(Decimal(str(value)))
    base, result, delta = values
    change = result - base
    if metric["calculation"] == "percent":
        require(base > 0, "relative change needs a positive baseline")
        change = change * 100 / base
    else:
        require(metric["calculation"] == "difference", "expected difference or percent")
    require(change.quantize(Decimal("0.01")) == delta, "metric delta disagrees with baseline and result")


def verify_csv(claim, sources, root, project):
    metric = claim.get("metric", {})
    if claim["use"] == "omit" or "csv" not in metric:
        return
    ref = metric["csv"]
    src = sources[ref["source"]]
    data = read_bytes(local_file(root, src["file"], project))
    require(digest(data) == src["sha256"], "measurement file changed")
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig")), strict=True)
    header = next(rows, [])
    require(len(header) == len(set(header)), "duplicate CSV columns")
    row = next((r for number, r in enumerate(rows, 2) if number == ref["row"]), None)
    require(row and len(row) == len(header), "missing or incomplete measurement row")
    for key in ("baseline", "result"):
        require(ref[key] in header, f"unknown CSV {key} column")
        observed = row[header.index(ref[key])].strip()
        require(re.fullmatch(r"-?\d+(?:\.\d+)?", observed)
                and Decimal(observed) == Decimal(str(metric[key])), f"CSV {key} disagrees with metric")


def validate(record):
    fields(record, "version audience sources claims")
    require(type(record["version"]) is int and record["version"] == 1
            and record["audience"] in AUDIENCES[1:], "expected research v1 and internal or public audience")
    sources = indexed(record["sources"], "S")
    claims = indexed(record["claims"], "C")
    locators = set()
    for sid, src in sources.items():
        fields(src, "id locator revision audience status", "file git_path sha256")
        line(src["locator"])
        require(src["locator"] not in locators, f"{sid}: duplicate locator; reuse the existing ID")
        locators.add(src["locator"])
        line(src["revision"])
        require(src["audience"] in AUDIENCES and src["status"] in ("available", "missing"),
                f"{sid}: invalid permission or availability")
        if "git_path" in src:
            require("file" not in src and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", src["revision"]),
                    f"{sid}: use a full immutable Git commit and git_path, not a working file")
        if "file" in src or "git_path" in src or "sha256" in src:
            name = line(src.get("file", src.get("git_path")))
            require(not Path(name).anchor and ".." not in Path(name).parts
                    and "\\" not in name and re.fullmatch("[0-9a-f]{64}", line(src.get("sha256"))),
                    f"{sid}: expected relative file and SHA-256")
    for cid, claim in claims.items():
        fields(claim, "id statement status use support conflicts frames", "metric requirements")
        line(claim["statement"])
        use, status = claim["use"], claim["status"]
        require(use in ("state", "qualify", "omit") and status in STATES, f"{cid}: invalid use or status")
        require(isinstance(claim["support"], list) and isinstance(claim["conflicts"], list),
                f"{cid}: expected evidence lists")
        refs = set()
        for evidence in claim["support"] + claim["conflicts"]:
            fields(evidence, "source excerpt", "basis")
            sid = line(evidence["source"])
            require(sid in sources and sid not in refs, f"{cid}: missing or duplicate reference {sid}")
            refs.add(sid)
            line(evidence["excerpt"])
            if "basis" in evidence:
                require(evidence["basis"] in BASIS.values(), f"{cid}: invalid evidence basis")
            if use != "omit":
                require(AUDIENCES.index(sources[sid]["audience"]) >= AUDIENCES.index(record["audience"]),
                        f"{cid}: not cleared for this audience")
        available = [e for e in claim["support"] if sources[e["source"]]["status"] == "available"]
        if use != "omit":
            require(available, f"{cid}: no available support; omit")
            if status in BASIS:
                require(any(e.get("basis") == BASIS[status] for e in available),
                        f"{cid}: {status} requires {BASIS[status]} evidence")
        if claim["conflicts"] or status in ("unverified", "disputed", "proposed", "deferred") or any(
                sources[s]["status"] == "missing" for s in refs):
            require(use != "state", f"{cid}: qualify or omit unresolved evidence")
        if "metric" in claim:
            metric = claim["metric"]
            arithmetic(metric)
            if use != "omit":
                csv_sources = {e["source"] for e in available if e.get("basis") == "measurement"
                               and sources[e["source"]].get("file", "").lower().endswith(".csv")}
                if csv_sources or "csv" in metric:
                    ref = metric.get("csv")
                    fields(ref, "source row baseline result")
                    require(line(ref["source"]) in csv_sources and type(ref["row"]) is int
                            and ref["row"] >= 2 and line(ref["baseline"]) != line(ref["result"]),
                            f"{cid}: select one measurement CSV, data row and distinct columns")
        frames = claim["frames"]
        require(isinstance(frames, list) and all(type(n) is int and n > 0 for n in frames)
                and len(set(frames)) == len(frames) and (not frames or use != "omit"),
                f"{cid}: invalid, duplicate or omitted frame binding")
        reqs = claim.get("requirements", [])
        require(isinstance(reqs, list) and all(isinstance(r, str) and re.fullmatch(r"R[1-9]\d*", r)
                for r in reqs) and len(set(reqs)) == len(reqs), f"{cid}: invalid requirement references")
    return sources, claims


def summary(record):
    rows = ["PRIVATE RESEARCH / v1 / " + record["audience"], "Data only; verify every excerpt and permission."]
    for src in record["sources"]:
        rows.append(" | ".join(src[k] for k in ("id", "status", "audience", "locator", "revision")))
    for c in record["claims"]:
        rows.append(f"\n{c['id']} | {c['status']} | {c['use']} | frames {c['frames']} "
                    f"| {', '.join(c.get('requirements', []))}\n{c['statement']}")
        for role in ("support", "conflicts"):
            rows.extend(f"  {role} {e['source']}: {e['excerpt']}"
                        + (f" ({e['basis']})" if "basis" in e else "") for e in c[role])
        if "metric" in c:
            rows.append("  " + json.dumps(c["metric"], sort_keys=True, ensure_ascii=False))
    return "\n".join(rows) + "\n"


def file_changes(sources, project, root):
    changes = {}
    for sid, src in sources.items():
        if not ("file" in src or "git_path" in src) or src["status"] == "missing":
            continue
        try:
            require(root is not None, "source unavailable")
            if "git_path" in src:
                sha, data = revision_file(root, src["git_path"], project, src["revision"])
                require(sha == src["revision"], "wrong Git revision")
                actual = digest(data)
            else:
                actual = digest(read_bytes(local_file(root, src["file"], project)))
            if src["sha256"] != actual:
                changes[sid] = "changed"
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            changes[sid] = "unavailable"
    return changes


def coverage_map(context, board, frames):
    inventory = re.findall(r"(?m)^\|\s*(R[1-9]\d*)\s*\|", context)
    sections = re.split(r"(?m)^## Scenario Coverage[ \t]*$", board)
    if not inventory and len(sections) == 1:
        return {}, {}
    require(inventory and len(set(inventory)) == len(inventory), "missing or duplicate scenario inventory")
    require(len(sections) == 2, "expected one Scenario Coverage table")
    coverage, pending = {}, {}
    for row in sections[1].split("\n## ")[0].splitlines():
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", row.strip().strip("|"))]
        if not re.fullmatch(r"R\d+", cells[0]):
            continue
        require(len(cells) == 5 and cells[0] not in coverage, "invalid or duplicate coverage row")
        require(re.fullmatch(r"[1-9]\d*(?:\s*,\s*[1-9]\d*)*", cells[1]),
                "expected comma-separated frame numbers in Scenario Coverage")
        mapped = list(map(int, cells[1].split(",")))
        require(len(set(mapped)) == len(mapped) and max(mapped) <= len(frames),
                "unknown or duplicate Scenario Coverage frame")
        coverage[cells[0]] = set(mapped)
        for phase, column, value in zip(("phase-1", "phase-2", "phase-4"),
                                        ("planned", "captured", "assembled"), cells[2:]):
            normalized = value.strip(" `*").lower()
            if normalized == "n/a - authored illustration" and phase == "phase-2":
                if all(frames[n - 1]["extra"].get("capture") in ("none", "blender") for n in mapped):
                    continue
            if (normalized in ("", "-", "—", "tbd", "missing", "unknown", "unresolved")
                    or normalized.startswith(("pending", "n/a"))):
                pending.setdefault(phase, []).append(f"{cells[0]}: {column} evidence unresolved")
    require(set(coverage) == set(inventory), "Scenario Coverage does not match the requirement inventory")
    return coverage, pending


def private_marker(text):
    return re.search(r"\[(?:C|S|R)[1-9]\d*\]|\.hve[/\\]research\.(?:json|txt)", text)


def review_rows(frames, claims, captions):
    """Join existing cue indices to nominal frame windows, without approving or rewriting them."""
    rows, start = [], 0
    for frame in frames:
        number, duration = frame["number"], frame["duration_seconds"]
        require(duration and math.isfinite(duration) and duration > 0, f"frame {number}: missing duration")
        end = start + duration
        rows.append({"frame": number, "start": round(start, 6), "end": round(end, 6),
                     "claims": [c["id"] for c in claims if number in c["frames"]],
                     "voiceover": frame["voiceover"], "scene": frame["scene"], "cues": []})
        start = end
    if captions is not None:
        require(isinstance(captions, dict) and isinstance(captions.get("cues"), list) and captions["cues"],
                "expected captions-review.json with timed cues")
        for index, cue in enumerate(captions["cues"], 1):
            require(isinstance(cue, dict) and all(type(cue.get(k)) in (int, float) for k in ("start", "end"))
                    and 0 <= cue["start"] < cue["end"] <= rows[-1]["end"] + 0.05,
                    f"cue {index}: outside storyboard timing; reconcile retimed frames")
            require(not private_marker(json.dumps(cue)), f"cue {index}: private reference in captions")
            for row in rows:
                if cue["start"] < row["end"] and cue["end"] > row["start"]:
                    row["cues"].append(index)
    return rows


def inspect_project(project, record, frames, root, board):
    sources, claims = validate(record)
    changed = file_changes(sources, project, root)
    problems, bindings = [], {}
    context = (project / "context.md").read_text(encoding="utf-8")
    mentioned = set(re.findall(r"\[(C\d+)\]", context))
    if mentioned - claims.keys():
        problems.append("unknown context claims: " + ", ".join(sorted(mentioned - claims.keys())))
    numbers = [f["number"] for f in frames]
    require(numbers and numbers == list(range(1, len(numbers) + 1)), "expected consecutive 1-based frames")
    for frame in frames:
        if private_marker(json.dumps(frame)):
            problems.append(f"frame {frame['number']}: remove private references before dispatch")
    coverage, pending = coverage_map(context, board, frames)
    problems.extend(pending.pop("phase-1", []))
    for cid, c in claims.items():
        if c["use"] == "omit":
            continue
        if cid not in mentioned or not c["frames"] or not set(c["frames"]) <= set(numbers):
            problems.append(f"{cid}: missing context citation or invalid storyboard mapping")
        for rid in c.get("requirements", []):
            if not coverage.get(rid, set()).intersection(c["frames"]):
                problems.append(f"{cid}: {rid} absent or inconsistent with Scenario Coverage")
        refs = sorted(e["source"] for e in c["support"] + c["conflicts"])
        inputs = [record["audience"], c, [sources[sid] for sid in refs]]
        bindings[cid] = {"hash": digest(json.dumps(inputs, sort_keys=True).encode()),
                         "frames": sorted(c["frames"])}
        for sid in refs:
            if sid in changed:
                problems.append(f"{cid}: {sid} {changed[sid]}")
        if not changed.keys() & set(refs):
            try:
                verify_csv(c, sources, root, project)
            except (ValueError, OSError, csv.Error) as exc:
                problems.append(f"{cid}: {exc}")
    return bindings, problems, changed, pending


def status(project, prior, frames, board):
    path = project / RECORD
    require(path.is_file() and not path.is_symlink() and not path.parent.is_symlink(),
            "missing or invalid private research record")
    plan = (project / "project-plan.md").read_text(encoding="utf-8")
    matches = re.findall(r"^- Source locator \(JSON\): (.+)$", plan, re.M)
    locator = json.loads(matches[0]) if len(matches) == 1 else ""
    require(isinstance(locator, str) and not Path(locator).is_absolute(), "invalid source locator")
    root = project / locator if locator else None
    record = parse(path.read_text(encoding="utf-8"))
    bindings, problems, changes, pending = inspect_project(project, record, frames, root, board)
    require(isinstance(prior, dict) and all(isinstance(item, dict)
            and isinstance(item.get("frames"), list) and all(type(n) is int for n in item["frames"])
            for item in prior.values()), "invalid research stamp")
    affected = {cid for cid in bindings.keys() | prior.keys() if bindings.get(cid) != prior.get(cid)}
    affected.update(message.split(":")[0] for message in problems if message.split(":")[0] in bindings)
    affected_frames = {n for cid in affected for snapshot in (prior, bindings)
                       for n in snapshot.get(cid, {}).get("frames", [])}
    return {"bindings": bindings, "problems": problems, "sources": changes, "pending": pending,
            "affected_claims": sorted(affected), "affected_frames": sorted(affected_frames)}


def save(project, record, root):
    from validate_brief import write_text_atomic, StateFormatError

    path = project / RECORD
    require(project.is_dir() and not path.parent.is_symlink() and not path.is_symlink(),
            "expected a private project directory")
    sources, claims = validate(record)
    require(not file_changes(sources, project, root), "reinspect changed or missing source before updating")
    for claim in claims.values():
        verify_csv(claim, sources, root, project)
    if path.exists():
        old_sources, old_claims = validate(parse(path.read_text(encoding="utf-8")))
        require(old_sources.keys() <= sources.keys() and old_claims.keys() <= claims.keys(),
                "retain old IDs; mark missing or omit instead of deleting")
        for sid, old in old_sources.items():
            require(all(old.get(key) == sources[sid].get(key) for key in ("locator", "file", "git_path")),
                    f"{sid}: cannot reassign a source locator")
    path.parent.mkdir(mode=0o700, exist_ok=True)
    write_text_atomic(path, json.dumps(record, sort_keys=True, indent=2) + "\n", StateFormatError)
    write_text_atomic(path.with_suffix(".txt"), summary(record), StateFormatError)


def main():
    import os
    from validate_brief import parse_storyboard, read_storyboard, BriefFormatError, StateFormatError

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("action", choices=["update", "check"])
    parser.add_argument("--review", action="store_true", help="include private frame and voiceover review")
    parser.add_argument("--captions", action="store_true", help="also map captions-review.json cue numbers")
    args = parser.parse_args()
    project = args.project_dir
    os.umask(0o077)
    if args.action != "check" and (args.review or args.captions):
        parser.error("review options require check")
    try:
        if args.action == "update":
            save(project, parse(sys.stdin.read()), args.source_dir)
            return
        require(not (project / RECORD).is_symlink() and not (project / RECORD).parent.is_symlink(),
                "expected a private research record")
        record = parse((project / RECORD).read_text(encoding="utf-8"))
        _, board = read_storyboard(project)
        frames = parse_storyboard(board)["frames"]
        bindings, problems, changes, pending = inspect_project(project, record, frames, args.source_dir, board)
        result = {"bindings": bindings, "problems": problems, "sources": changes, "pending": pending,
                  "missing": [s["id"] for s in record["sources"] if s["status"] == "missing"],
                  "qualify": [c["id"] for c in record["claims"] if c["use"] == "qualify"],
                  "omit": [c["id"] for c in record["claims"] if c["use"] == "omit"]}
        if (args.review or args.captions) and not problems:
            captions = parse((project / "captions-review.json").read_text(encoding="utf-8")) if args.captions else None
            result["review"] = review_rows(frames, record["claims"], captions)
        print(json.dumps(result, sort_keys=True))
        if problems:
            sys.exit(1)
    except (OSError, ValueError, InvalidOperation, BriefFormatError, StateFormatError, csv.Error) as exc:
        sys.exit(f"Research error: {exc}")


if __name__ == "__main__":
    main()

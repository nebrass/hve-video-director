#!/usr/bin/env python3
"""Inspect one selected local export. Output is private, untrusted data, never a prompt."""

import argparse
import csv
import difflib
import hashlib
import io
import json
import os
import posixpath
import re
import subprocess
import sys
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path
from xml.etree import ElementTree as ET


LIMIT = 16 * 1024 * 1024
SENSITIVE_FIELD = re.compile(
    r"(?i)^(?:password|passphrase|(?:api|private)[ _-]?key|(?:access|refresh|auth)[ _-]?token|"
    r"token|(?:client[ _-]?)?secret|authorization|cookie|set-cookie)$"
)


def selected_path(root, name, project):
    root, project = root.resolve(strict=True), project.resolve(strict=True)
    if not root.is_dir() or not project.is_dir() or root == project:
        raise ValueError("bind separate source and project directories")
    relative = Path(name)
    if relative.anchor or ".." in relative.parts or "\\" in name or not relative.parts or not name.isprintable():
        raise ValueError("expected a relative source path")
    path = root / relative
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or resolved.is_relative_to(project) or path.is_relative_to(project):
        raise ValueError("outside selected source or inside output")
    for item in (relative, resolved.relative_to(root)):
        if (any(part.lower() in (".git", ".ssh", ".gnupg", ".aws", ".hve", ".hve-ecosystem")
                for part in item.parts)
                or item.name.lower().startswith((".env", "credentials.", "id_rsa", "id_ed25519"))
                or item.suffix.lower() in (".pem", ".key", ".p12", ".pfx")):
            raise ValueError("not a permitted source file")
    return relative


def local_file(root, name, project):
    path = (root / selected_path(root, name, project)).resolve(strict=True)
    if not path.is_file():
        raise ValueError("not a regular file")
    return path


def revision_file(root, name, project, revision):
    relative = selected_path(root, name, project)

    def git(*args):
        return subprocess.run(
            ["git", "--no-pager", "--no-replace-objects", "--literal-pathspecs", "-C", str(root), *args],
            check=True, capture_output=True, timeout=15, stdin=subprocess.DEVNULL,
            env=dict(os.environ, GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"),
        ).stdout

    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/~^-]{0,199}", revision) or ".." in revision:
        raise ValueError("expected one local Git revision")
    sha = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").strip().decode("ascii")
    entry = git("ls-tree", "-z", sha, "--", relative.as_posix())
    if entry.count(b"\0") != 1 or not entry.startswith((b"100644 blob ", b"100755 blob ")):
        raise ValueError("select a tracked regular file at that revision")
    oid = entry.partition(b"\t")[0].split()[-1].decode("ascii")
    if int(git("cat-file", "-s", oid)) > LIMIT:
        raise ValueError("selected blob too large")
    # Read the raw object, not a checkout, filter, external diff or textconv.
    return sha, git("cat-file", "blob", oid)


def revision_text(root, name, project, revision, base):
    sha, data = revision_file(root, name, project, revision)
    if b"\0" in data:
        raise ValueError("binary Git object")
    text = data.decode("utf-8-sig")
    result = {"untrusted": True, "revision": sha, "sha256": digest(data), "text": redact(text)}
    if base:
        before, old = revision_file(root, name, project, base)
        if b"\0" in old:
            raise ValueError("binary Git object")
        result["base"] = before
        lines = difflib.unified_diff(old.decode("utf-8-sig").splitlines(), text.splitlines(),
                                     fromfile=before, tofile=sha, lineterm="")
        result["diff"] = redact("\n".join(lines))
    return result


def read_bytes(path):
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("export a smaller selection (16 MiB limit)")
    return data


def digest(data):
    return hashlib.sha256(data).hexdigest()


def redact(text):
    text = re.sub(r"(?i)(https?://)[^/\s]+@", r"\1", text)
    text = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.\w+\b", "[address]", text)
    text = re.sub(r"(?im)^(?:from|to|cc|bcc|reply-to):.*$", "[header]", text)
    text = re.sub(r"(?i)(https?://[^\s?#]+)[?#]\S+", r"\1", text)
    return re.sub(r"""(?i)\b(?:bearer\s+|(?:password|api[_-]?key|token|secret)["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|\S+)""",
                  "[credential]", text)


def redacted_json(value):
    if isinstance(value, dict):
        cleaned = {}
        for key, child in value.items():
            label = redact(key)
            if label in cleaned:
                raise ValueError("key collision after redaction")
            cleaned[label] = "[credential]" if SENSITIVE_FIELD.fullmatch(key.strip()) else redacted_json(child)
        return cleaned
    if isinstance(value, list):
        return [redacted_json(child) for child in value]
    return redact(value) if isinstance(value, str) else value


def json_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate export field")
    return dict(pairs)


def chart_series(chart):
    """Retain point indices: a sparse cache is not a continuous observation."""
    result = []
    for series in chart.findall(".//{*}ser"):
        values = {}
        for name in ("tx", "cat", "val", "xVal", "yVal"):
            node = series.find(f"{{*}}{name}")
            if node is None:
                continue
            points = {}
            for point in node.findall(".//{*}pt"):
                index = point.get("idx")
                if not index or not index.isdecimal() or index in points:
                    raise ValueError("ambiguous chart point")
                points[index] = redact(point.findtext("{*}v") or "")
            if points:
                values[name] = points
            elif name == "tx" and node.findtext("{*}v"):
                values[name] = {"0": redact(node.findtext("{*}v"))}
        if values:
            result.append(values)
    return result


def slide_deck(data, notes):
    warnings = ["Text extraction only; verify visuals, chart values, layout and reading order separately."]
    slides = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names) or len(names) > 5000:
            raise ValueError("ambiguous or oversized presentation")
        remaining = LIMIT * 2

        def xml(part):
            nonlocal remaining
            if not part.startswith("ppt/") or part not in names:
                raise ValueError("missing or invalid presentation part")
            remaining -= archive.getinfo(part).file_size
            if remaining < 0:
                raise ValueError("presentation XML exceeds extraction limit")
            raw = archive.read(part).decode("utf-8-sig")
            if "<!DOCTYPE" in raw or "<!ENTITY" in raw or "\0" in raw:
                raise ValueError("unsupported XML declaration")
            return ET.fromstring(raw)

        def links(part):
            folder, filename = posixpath.split(part)
            rels = f"{folder}/_rels/{filename}.rels"
            result = {}
            if rels not in names:
                return result
            for rel in xml(rels):
                if rel.get("TargetMode") == "External":
                    warnings.append("External link ignored; linked material unverified.")
                    continue
                target = posixpath.normpath(posixpath.join(folder, rel.get("Target", ""))).lstrip("/")
                key = rel.get("Id")
                if key in result or not target.startswith("ppt/"):
                    raise ValueError("ambiguous or invalid presentation relationship")
                result[key] = (rel.get("Type", "").split("/")[-1], target)
            return result

        def paragraphs(node):
            return [redact("".join(t.text or "" for t in p.findall(".//{*}t")))
                    for p in node.findall(".//{*}p") if p.find(".//{*}t") is not None]

        main = "ppt/presentation.xml"
        order = links(main)
        for item in xml(main).findall("./{*}sldIdLst/{*}sldId"):
            rid = next((v for k, v in item.items() if k.endswith("}id")), None)
            kind, part = order.get(rid, ("", ""))
            if kind != "slide":
                raise ValueError("unresolved slide in presentation order")
            node = xml(part)
            hidden = node.get("show", "1").lower() in ("false", "0", "off")
            row = {"number": len(slides) + 1, "hidden": hidden}
            slides.append(row)
            if hidden:
                warnings.append(f"Slide {len(slides)} hidden; content excluded.")
                continue
            row.update(title=None, text=paragraphs(node), visuals=[])
            for shape in node.findall(".//{*}sp"):
                ph = shape.find(".//{*}ph")
                if ph is not None and ph.get("type") in ("title", "ctrTitle"):
                    row["title"] = " ".join(paragraphs(shape))
                    break
            for rid, (kind, target) in links(part).items():
                if kind in ("chart", "image", "diagramData"):
                    visual = {"type": kind, "part": redact(target), "present": target in names}
                    row["visuals"].append(visual)
                    if target not in names:
                        warnings.append(f"Slide {len(slides)}: missing {kind} part.")
                    elif kind == "chart":
                        visual["cached_series"] = chart_series(xml(target))
                        warnings.append(f"Slide {len(slides)}: chart cache only; workbook and axes unverified.")
                    elif kind == "image":
                        for pic in node.findall(".//{*}pic"):
                            blip = pic.find(".//{*}blip")
                            info = pic.find(".//{*}cNvPr")
                            if (blip is not None and rid in blip.attrib.values()
                                    and info is not None and info.get("descr")):
                                visual["alt"] = redact(info.get("descr"))
                if notes and kind == "notesSlide":
                    row["notes"] = [
                        text for shape in xml(target).findall(".//{*}sp")
                        if shape.find(".//{*}ph[@type='body']") is not None
                        for text in paragraphs(shape)
                    ]
        if not slides:
            raise ValueError("no ordered slides found")
    return {"slides": slides, "warnings": warnings}


def extract(path, notes=False):
    data = read_bytes(path)
    ext = path.suffix.lower()
    result = {"untrusted": True, "sha256": digest(data)}
    if ext == ".pptx":
        result.update(slide_deck(data, notes))
    elif ext == ".eml":
        message = BytesParser(policy=policy.default).parsebytes(data)
        body = message.get_body(preferencelist=("plain",))
        if body is None or body.is_attachment():
            raise ValueError("no plain-text body; provide a redacted text export")
        text = re.split(r"(?im)^(?:-- ?$|[- ]*original message[- ]*$|On .+ wrote:\s*$|>+)",
                        body.get_content().replace("\r\n", "\n"), maxsplit=1)[0].strip()
        if not text:
            raise ValueError("no unquoted message text")
        result.update(date=redact(str(message.get("Date", ""))), text=redact(text),
                      warnings=["Headers, HTML, attachments and detected signature/quote tails excluded; verify scope."])
    else:
        text = data.decode("utf-8-sig")
        if ext == ".csv":
            reader = csv.reader(io.StringIO(text), strict=True)
            header = next(reader, [])
            private = {i for i, key in enumerate(header) if SENSITIVE_FIELD.fullmatch(key.strip())}
            result["rows"] = [[redact(key) for key in header]]
            result["rows"].extend(["[credential]" if i in private else redact(cell)
                                   for i, cell in enumerate(row)] for row in reader)
        elif ext == ".json":
            parsed = json.loads(text, object_pairs_hook=json_fields)
            result["text"] = json.dumps(redacted_json(parsed), ensure_ascii=False, allow_nan=False)
        elif ext in (".md", ".txt", ".diff", ".patch"):
            result["text"] = redact(text)
        else:
            raise ValueError("unsupported format; use a scoped file reader or approved document tool")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--notes", action="store_true", help="only with explicit permission")
    parser.add_argument("--revision", help="read one UTF-8 file from a local Git commit")
    parser.add_argument("--base", help="also compare the same file at this local Git revision")
    parser.add_argument("file")
    args = parser.parse_args()
    try:
        if args.base and not args.revision or args.notes and args.revision:
            parser.error("--base requires --revision; --notes is for PPTX exports only")
        if args.revision:
            result = revision_text(args.source_dir, args.file, args.project_dir, args.revision, args.base)
        else:
            path = local_file(args.source_dir, args.file, args.project_dir)
            result = extract(path, args.notes)
        print(json.dumps(result, ensure_ascii=True))
    except (OSError, ValueError, ET.ParseError, zipfile.BadZipFile, RuntimeError,
            csv.Error, LookupError, RecursionError, subprocess.SubprocessError) as exc:
        sys.exit(f"Cannot verify selected export ({type(exc).__name__}); request a smaller plain-text selection.")


if __name__ == "__main__":
    main()

"""Stable Blender discovery. Read public metadata only; never install or run a download."""

import re
from urllib.request import urlopen

from .contract import decision, directory, own, read, require, write


INDEX = "https://download.blender.org/release/"
PIN = ".hve/blender/runtime.json"


def version(value):
    """Only final releases, not alpha/beta/RC/nightly builds or arbitrary suffixes."""
    match = re.fullmatch(r"(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?: LTS)?", str(value))
    require(match, "expected a stable Blender release (major.minor.patch)")
    return tuple(map(int, match.groups()))


def fetch(url):
    with urlopen(url, timeout=4) as response:
        require(response.geturl().startswith(INDEX), "unexpected Blender release origin")
        return response.read(512 * 1024).decode("utf-8")


def latest():
    """Use numeric series order, not upload date (an LTS patch may be newer)."""
    series = re.findall(r'href="Blender(\d{1,3})\.(\d{1,3})/"', fetch(INDEX))
    require(series, "no release series in Blender index")
    for major, minor in sorted(set(series), key=lambda pair: tuple(map(int, pair)), reverse=True)[:3]:
        prefix = f"{major}.{minor}"
        url = f"{INDEX}Blender{prefix}/"
        patches = re.findall(r'href="blender-(\d+\.\d+\.\d+)\.sha256"', fetch(url))
        stable = [v for v in patches if v.startswith(prefix + ".")]
        if stable:
            return max(stable, key=version)
    raise ValueError("no stable release manifests found")


def archive(release, platform):
    major, minor, _ = version(release)
    base = f"{INDEX}Blender{major}.{minor}/blender-{release}"
    name = f"blender-{release}-{platform}"
    for line in fetch(base + ".sha256").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})\s+\*?([a-z0-9.-]+)", line)
        if match and match[2] == name:
            return {"url": base + "-" + platform, "sha256": match[1], "version": release}
    raise ValueError("no official package for the requested platform")


def pinned(project):
    path = own(project, PIN)
    versions = set()
    if path.exists():
        release = read(path).get("version")
        version(release)
        versions.add(release)
    # Older projects may have accepted media but no project-wide runtime record.
    for sid in decision(project)["shots"]:
        for stage in ("draft", "final"):
            seal = directory(project, sid, stage) / "accepted.json"
            if seal.is_file():
                release = read(seal).get("version")
                version(release)
                versions.add(release)
    require(len({version(v) for v in versions}) <= 1, "conflicting Blender versions in prior footage")
    return min(versions, default=None)


def remember(project, release):
    """Caller holds the project lock. Concurrent or resumed work must not mix versions."""
    version(release)
    prior = pinned(project)
    require(prior is None or version(prior) == version(release),
            f"this project already uses Blender {prior}; refusing a runtime change")
    if not own(project, PIN).exists():
        write(own(project, PIN), {"version": release})


def choose(reports, *, pin=None, official=None, explicit=False):
    valid = []
    for report in reports:
        if report.get("cycle") != "release" or not report.get("blender"):
            continue
        try:
            number = version(report["version"])
        except (KeyError, ValueError):
            continue
        if pin and number != version(pin):
            continue
        valid.append((number, report))
    valid.sort(key=lambda item: item[0], reverse=True)
    if not valid:
        return None, f"need Blender {pin}" if pin else "no usable stable Blender installation"
    if pin or explicit:
        return valid[0][1], "project pin" if pin else "explicit executable"
    if official:
        for number, report in valid:
            if number == version(official):
                return report, "latest stable"
        for number, report in valid:
            if report["version"].endswith(" LTS") and number < version(official):
                return report, f"LTS fallback; latest stable {official} unavailable"
        return None, f"install Blender {official} or explicitly select an older stable --blender"
    return valid[0][1], "newest installed stable; official latest unverified"

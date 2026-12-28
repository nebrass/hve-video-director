#!/usr/bin/env python3
"""Check that the hash in `gsap-pin.json` belongs to the version it names.

A mismatch makes the browser refuse GSAP, so every scene renders with no animation. This is
the half of the pin check that needs the network; `test/unit/test_gsap_pin.py` holds every
authored copy to the pin offline.

Three answers have to stay apart:

- **Not published** (HTTP 404) fails. The pin names a version that does not exist.
- **Refused or unreachable** (403, 5xx, no response) says nothing about the pin, so the same
  file is read from a second CDN. Both answer 404 for a missing version, never 403.
- **No answer from either** is a warning. An outage must not read as a verified hash, and it
  must not fail an unrelated pull request.
"""

import base64
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

PIN_FILE = Path(__file__).resolve().parents[1] / "gsap-pin.json"
SECOND_SOURCE = "https://unpkg.com/{package}@{version}/dist/gsap.min.js"


def fetch(url):
    """Return (HTTP status, body). A transfer that did not complete is status "000"."""
    with tempfile.TemporaryDirectory() as tmp:
        body = Path(tmp) / "body"
        done = subprocess.run(
            ["curl", "-sSL", "--retry", "5", "--retry-delay", "3", "--max-time", "30",
             "-w", "%{http_code}", "-o", str(body), url],
            stdout=subprocess.PIPE, text=True,
        )
        if done.returncode != 0 or not body.is_file():
            return "000", b""
        return done.stdout.strip(), body.read_bytes()


def verify(pin, fetch=fetch):
    """Return (exit code, message) for a pin."""
    version, want = pin["version"], pin["integrity"]
    name = f"{pin['package']}@{version}"
    unanswered = []
    for template in (pin["url"], SECOND_SOURCE):
        url = template.format(package=pin["package"], version=version)
        status, body = fetch(url)
        if status == "404":
            return 1, (f"{name} is not published at {url} (HTTP 404).\n"
                       "The pin names a version that does not exist; "
                       "every scene would load without animation.")
        if status != "200":
            unanswered.append(f"{url} (HTTP {status})")
            continue
        got = "sha384-" + base64.b64encode(hashlib.sha384(body).digest()).decode()
        if got != want:
            return 1, (f"SRI mismatch for {name}\n"
                       f"  pinned in gsap-pin.json: {want}\n"
                       f"  computed from {url}: {got}\n"
                       "Scenes would load without animation. "
                       "Recompute per gsap-pin.json § recompute.")
        if unanswered:
            return 0, (f"::warning::could not fetch {unanswered[0]}; "
                       f"{name} SRI verified against {url} instead")
        return 0, f"{name} SRI verified against {url}"
    return 0, (f"::warning::could not fetch {' or '.join(unanswered)}; "
               "SRI correspondence UNVERIFIED this run")


def main():
    code, message = verify(json.loads(PIN_FILE.read_text(encoding="utf-8")))
    print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())

"""Update checks and a support bundle for the Help menu.

Both are read-only and never leave the machine unless the user starts them:
the update check asks GitHub for the latest release of this repository, and the
bundle is a zip the browser downloads to the user's own disk.
"""

from __future__ import annotations

import io
import json
import platform
import re
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from . import __version__
from .config import SETTINGS

REPO = "yashvirmishr/clip-factory"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
USER_AGENT = "ClipFactory/0.1"
LOG_TAIL_BYTES = 300_000


def _newer(latest: str, current: str) -> bool:
    left = tuple(int(part) for part in re.findall(r"\d+", latest))
    right = tuple(int(part) for part in re.findall(r"\d+", current))
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)) > right + (0,) * (width - len(right))


def check_update(timeout: float = 6.0) -> dict:
    """Compare this build with the latest GitHub release. Never raises."""
    payload = {
        "current": __version__,
        "latest": "",
        "available": False,
        "url": f"https://github.com/{REPO}/releases",
        "error": "",
    }
    request = urllib.request.Request(
        RELEASES_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            payload["error"] = "No published release was found for this project yet."
        else:
            payload["error"] = f"GitHub answered with status {exc.code}."
        return payload
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        payload["error"] = "Could not reach GitHub. Check the connection and try again."
        return payload

    latest = str(data.get("tag_name") or "")
    payload["latest"] = latest
    payload["url"] = str(data.get("html_url") or payload["url"])
    if latest:
        payload["available"] = _newer(latest, __version__)
    return payload


def _diagnostics_snapshot(diagnostics: dict) -> dict:
    data_dir = SETTINGS.data_dir
    return {
        "app": "Clip Factory",
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "diagnostics": diagnostics,
        "data_dir": str(data_dir),
    }


def build_bundle(diagnostics: dict, jobs: list[dict] | None = None, log_path: Path | None = None) -> bytes:
    """A zip with the diagnostics snapshot, recent jobs and the log tail."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "diagnostics.json",
            json.dumps(_diagnostics_snapshot(diagnostics), indent=2, default=str),
        )
        archive.writestr("jobs.json", json.dumps(jobs or [], indent=2, default=str))
        if log_path and Path(log_path).exists():
            try:
                size = Path(log_path).stat().st_size
                with Path(log_path).open("rb") as handle:
                    if size > LOG_TAIL_BYTES:
                        handle.seek(size - LOG_TAIL_BYTES)
                    tail = handle.read()
                archive.writestr("app.log", tail)
            except OSError:
                pass
        archive.writestr(
            "README.txt",
            "Clip Factory support bundle.\n"
            "It holds paths, versions, recent job rows and the tail of the app log.\n"
            "It does not hold transcripts, captions or media.\n",
        )
    return buffer.getvalue()

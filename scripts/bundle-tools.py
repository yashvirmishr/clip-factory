#!/usr/bin/env python3
"""Download the pinned external programs into a folder for the installer.

Usage: python scripts/bundle-tools.py [destination]

The release build calls this so a fresh install already has ffmpeg,
whisper.cpp and llama-server instead of needing a connection on first run.
Hashes and URLs come from backend/clipper/tools.py, the same source the
in-app Programs installer uses.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from clipper import tools  # noqa: E402


def main() -> int:
    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / ".build-release" / "bundled-tools"
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    for tool_id, tool in tools.TOOLS.items():
        present = all((destination / name).exists() for name in tool.provides)
        if present:
            print(f"{tool.label} {tool.version} already bundled")
            continue
        print(f"Downloading {tool.label} {tool.version} …")
        tools.install(tool_id, progress=lambda stage, pct, detail="": None, destination=destination)
        print(f"  {tool.label} bundled")
    print(f"Programs are in {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Disk use and cleanup for the app's own data folder.

Analysis artifacts, preview copies, renders and export folders grow without a
limit. This module answers "what is using the space" and deletes only things
the app can rebuild or that the user explicitly clears; imported originals and
downloaded models are never touched.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .config import SETTINGS

LABELS = {
    "media": "Imported videos",
    "renders": "Rendered clips",
    "exports": "Export folders",
    "artifacts": "Analysis data and previews",
    "models": "Models",
    "bin": "Programs",
    "filmcraft-web": "FilmCraft editor",
    "logs": "Logs",
}

CLEANABLE = {"renders", "exports", "artifacts"}


def _dir_stats(path: Path) -> tuple[int, int]:
    total = 0
    files = 0
    if not path.exists():
        return 0, 0
    for entry in path.rglob("*"):
        try:
            if entry.is_file():
                total += entry.stat().st_size
                files += 1
        except OSError:
            continue
    return total, files


def dir_size(path: Path) -> int:
    return _dir_stats(path)[0]


def clear_dir_contents(path: Path) -> tuple[int, int]:
    """Delete everything inside one folder, keeping the folder itself."""
    freed = 0
    removed = 0
    if not path.exists():
        return 0, 0
    for entry in list(path.iterdir()):
        try:
            if entry.is_dir():
                size, files = _dir_stats(entry)
                shutil.rmtree(entry, ignore_errors=True)
                freed += size
                removed += files
            else:
                size = entry.stat().st_size
                entry.unlink(missing_ok=True)
                freed += size
                removed += 1
        except OSError:
            continue
    return freed, removed


def summary() -> dict:
    root = SETTINGS.data_dir
    root.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []
    for child in root.iterdir():
        if not child.is_dir() or child.name.startswith("."):
            continue
        entries.append(
            {
                "name": child.name,
                "label": LABELS.get(child.name, child.name.replace("-", " ").title()),
                "bytes": dir_size(child),
                "cleanable": child.name in CLEANABLE,
            }
        )
    entries.sort(key=lambda item: item["bytes"], reverse=True)
    try:
        free_gb = round(shutil.disk_usage(root).free / 1e9, 1)
    except OSError:
        free_gb = 0.0
    return {"data_dir": str(root), "entries": entries, "free_gb": free_gb}


def cleanup(targets: list[str] | None = None) -> dict:
    """Clear rendered clips, export folders or analysis data. Idempotent."""
    root = SETTINGS.data_dir.resolve()
    wanted = [name for name in (targets or []) if name in CLEANABLE]
    if not wanted:
        raise ValueError("Choose what to clear: renders, exports or analysis data.")
    freed = 0
    removed = 0
    cleared: list[str] = []
    for name in wanted:
        path = (root / name).resolve()
        # The server talks about paths it owns; never step outside the data
        # folder even if a setting points elsewhere.
        if root not in path.parents:
            continue
        size, count = clear_dir_contents(path)
        freed += size
        removed += count
        cleared.append(name)
    return {
        "cleared": cleared,
        "freed_bytes": freed,
        "removed_files": removed,
        "storage": summary(),
    }

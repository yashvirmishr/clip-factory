"""FilmCraft Web: the optional in-app editing suite.

FilmCraft (https://github.com/storytold/filmcraft) is an open-source video
editor. Its web build is a static site (one wasm file plus its glue), so the
app can host it on the loopback server and show it in an Editor area. Nothing
is downloaded until the user presses Install, and nothing leaves the machine.

The pinned release is checked against GitHub's published SHA-256 before it is
unpacked, the same rule the model and program downloads follow.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import storage
from .config import SETTINGS

USER_AGENT = "ClipFactory/0.1"

FILMCRAFT = {
    "version": "0.21.1",
    "url": "https://github.com/storytold/filmcraft/releases/download/v0.21.1/filmcraft-web-0.21.1.zip",
    "sha256": "76ac2218397c3a1452dd3b9c7f434be1040820e9d4eff0d6c25f272276200854",
    "size": 23_528_275,
    "homepage": "https://github.com/storytold/filmcraft",
    "license": "MIT OR Apache-2.0",
}


def _folder() -> Path:
    return (SETTINGS.data_dir / "filmcraft-web").resolve()


def editor_dir() -> Path:
    path = _folder()
    path.mkdir(parents=True, exist_ok=True)
    return path


def installed() -> bool:
    folder = _folder()
    return (folder / "index.html").exists() and any(folder.glob("*.wasm"))


def status() -> dict:
    ready = installed()
    size = storage.dir_size(_folder()) if ready else FILMCRAFT["size"]
    return {
        "installed": ready,
        "version": FILMCRAFT["version"] if ready else "",
        "available_version": FILMCRAFT["version"],
        "size_mb": round(size / 1e6, 1),
        "homepage": FILMCRAFT["homepage"],
        "license": FILMCRAFT["license"],
    }


def _safe_name(info: zipfile.ZipInfo) -> str:
    name = info.filename.replace("\\", "/")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if name.startswith("/") or ".." in parts:
        raise RuntimeError(f"{info.filename!r} in the archive is not a safe path.")
    return "/".join(parts)


def install(progress=None) -> dict:
    """Download, verify and unpack FilmCraft Web. Returns the fresh status."""
    report = progress or (lambda *_: None)
    folder = editor_dir()
    part = folder / ".filmcraft-web.download"
    report("download", 0.0, f"FilmCraft {FILMCRAFT['version']}")

    def tick(fraction: float, written: int, total: int) -> None:
        report(
            "download",
            round(fraction * 0.8, 4),
            f"FilmCraft {written / 1e6:.0f} of {total / 1e6:.0f} MB",
        )

    if not (part.exists() and part.stat().st_size == FILMCRAFT["size"]):
        request = urllib.request.Request(FILMCRAFT["url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=120) as response:
            total = int(response.headers.get("Content-Length") or 0) or FILMCRAFT["size"]
            written = 0
            with part.open("wb") as handle:
                while True:
                    chunk = response.read(1 << 20)
                    if not chunk:
                        break
                    handle.write(chunk)
                    written += len(chunk)
                    tick(min(0.99, written / total), written, total)

    report("verify", 0.85, "checking the download")
    digest = hashlib.sha256()
    with part.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != FILMCRAFT["sha256"]:
        part.unlink(missing_ok=True)
        raise RuntimeError(
            "The FilmCraft download did not match its pinned SHA-256, so it was "
            "deleted. Check the connection or try again."
        )

    report("unpack", 0.92, "unpacking FilmCraft")
    with tempfile.TemporaryDirectory(dir=str(folder), prefix=".unpack-") as staging:
        root = Path(staging)
        with zipfile.ZipFile(part) as bundle:
            names: list[str] = []
            for info in bundle.infolist():
                if info.is_dir():
                    continue
                name = _safe_name(info)
                if not name:
                    continue
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, target.open("wb") as handle:
                    shutil.copyfileobj(source, handle, 1 << 20)
                names.append(name)
        # The zip keeps the site in a top-level filmcraft-web-<version>/ folder.
        # Serve the files from the editor folder root so the iframe URL stays
        # /editor/ whatever the archive layout is.
        index = next((p for p in root.rglob("index.html")), None)
        if index is None:
            raise RuntimeError("The FilmCraft archive did not contain index.html.")
        site = index.parent
        for existing in folder.iterdir():
            if existing == part or existing.name.startswith(".unpack-"):
                continue
            if existing.is_dir():
                shutil.rmtree(existing, ignore_errors=True)
            else:
                existing.unlink(missing_ok=True)
        for entry in site.iterdir():
            shutil.move(str(entry), str(folder / entry.name))
    part.unlink(missing_ok=True)
    report("done", 1.0, "FilmCraft editor installed")
    return {"editor": status()}


def projects_dir() -> Path:
    path = (SETTINGS.data_dir / "filmcraft-projects").resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_project_name(name: str) -> str:
    base = str(name or "").replace("\\", "/").split("/")[-1].strip()
    base = re.sub(r"[^\w.\- ]", "", base).strip(" .")
    if not base or base in {".", ".."} or len(base) > 120:
        raise ValueError("invalid project name")
    return base


def list_projects() -> list[dict]:
    folder = projects_dir()
    items = []
    for path in folder.iterdir():
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append({"name": path.name, "bytes": stat.st_size, "modified": stat.st_mtime})
    items.sort(key=lambda item: item["modified"], reverse=True)
    return items


def save_project(name: str, data: bytes) -> dict:
    safe = _safe_project_name(name)
    folder = projects_dir()
    target = (folder / safe).resolve()
    if target.parent != folder:
        raise ValueError("invalid project name")
    part = target.with_name(target.name + ".part")
    part.write_bytes(data)
    os.replace(part, target)
    return {"name": safe, "bytes": len(data)}


def project_path(name: str) -> Path:
    safe = _safe_project_name(name)
    path = (projects_dir() / safe).resolve()
    if path.parent != projects_dir() or not path.is_file():
        raise FileNotFoundError(safe)
    return path


def rename_project(old_name: str, new_name: str) -> dict:
    source = project_path(old_name)
    safe = _safe_project_name(new_name)
    target = (projects_dir() / safe).resolve()
    if target.parent != projects_dir():
        raise ValueError("invalid project name")
    if target.exists():
        raise FileExistsError(safe)
    os.replace(source, target)
    return {"name": safe}


def delete_project(name: str) -> dict:
    path = project_path(name)
    path.unlink(missing_ok=True)
    return {"ok": True, "name": path.name}


def remove() -> dict:
    storage.clear_dir_contents(_folder())
    return status()

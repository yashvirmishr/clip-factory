"""Model manager: what is installed, what fits this machine, what is in use.

The manifest and the resumable downloader existed but nothing drove them, which
left the app dependent on someone setting ``CLIPPER_WHISPER_CLI`` by hand. This is
the missing middle: list, download with progress, activate, and persist the choice
so the next launch remembers it.

Two rules that keep it from being a download button with no judgement:

* a model that does not fit in free memory is still listed and still installable,
  but it is flagged - refusing outright is wrong, silently letting someone load a
  4.7 GB model into 2 GB of headroom is worse;
* activation writes to ``config.json`` immediately, so "it works until you restart"
  is not a failure mode.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path

from . import hardware
from .config import SETTINGS

ACTIVE_KEYS = {
    "asr": "whisper_model_path",
    "vad": "vad_model_path",
    "llm": "llm_model_path",
}

KINDS = ("asr", "vad", "llm", "face")
MODEL_SUFFIXES = (".bin", ".gguf", ".onnx")
USER_AGENT = "ClipFactory/0.1"


@dataclass
class ModelStatus:
    id: str
    kind: str
    label: str
    size_gb: float
    min_tier: str
    speed: str
    filename: str
    installed: bool
    active: bool
    fits: bool
    path: str
    tier_ok: bool
    custom: bool = False
    sha256: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "size_gb": self.size_gb,
            "min_tier": self.min_tier,
            "speed": self.speed,
            "filename": self.filename,
            "installed": self.installed,
            "active": self.active,
            "fits": self.fits,
            "path": self.path,
            "tier_ok": self.tier_ok,
            "custom": self.custom,
            "sha256": self.sha256,
        }


def models_dir() -> Path:
    path = (SETTINGS.data_dir / "models").resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _registry_path() -> Path:
    return models_dir() / "custom-models.json"


def custom_models() -> list[dict]:
    """Models added by URL, stored next to the files they describe.

    A JSON sidecar rather than the app database: the record and the download
    live in the same folder, and a model folder copied to another machine keeps
    working without a migration.
    """
    try:
        payload = json.loads(_registry_path().read_text("utf-8"))
    except (OSError, ValueError):
        return []
    items = payload.get("models", []) if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("kind") not in KINDS or not item.get("id") or not item.get("filename"):
            continue
        item.setdefault("custom", True)
        item.setdefault("min_tier", "A")
        item.setdefault("speed", "custom model")
        out.append(item)
    return out


def all_models() -> list[dict]:
    return [*hardware.MODELS, *custom_models()]


def _save_registry(items: list[dict]) -> None:
    target = _registry_path()
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({"version": 1, "models": items}, indent=2), "utf-8")
    os.replace(temporary, target)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32] or "model"


def _remote_size_gb(url: str) -> float:
    """Best-effort size from the server, so a custom row is not labelled 0 GB."""
    try:
        request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=15) as response:
            length = int(response.headers.get("Content-Length") or 0)
        return round(length / 1e9, 3) if length > 0 else 0.0
    except (OSError, ValueError):
        return 0.0


def _default_tier(size_gb: float) -> str:
    if size_gb <= 0.7:
        return "A"
    if size_gb <= 1.6:
        return "B"
    if size_gb <= 4.0:
        return "C"
    return "D"


def add_custom(payload: dict) -> dict:
    """Register a model that is not in the shipped manifest.

    The URL is not fetched here beyond a size probe: a custom entry must be
    visible and removable even when the machine is offline. The checksum, when
    one is supplied, is enforced after the download completes.
    """
    label = str(payload.get("label") or "").strip()
    if not 1 <= len(label) <= 80:
        raise ValueError("give the model a name of 1 to 80 characters")
    kind = str(payload.get("kind") or "").strip()
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    url = str(payload.get("url") or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("the model needs an http(s) download URL")
    filename = str(payload.get("filename") or "").strip()
    if not filename or filename != Path(filename).name or filename in (".", ".."):
        raise ValueError("filename must be a plain file name, not a path")
    if Path(filename).suffix.lower() not in MODEL_SUFFIXES:
        raise ValueError(f"filename must end in {', '.join(MODEL_SUFFIXES)}")
    sha256 = str(payload.get("sha256") or "").strip().lower()
    if sha256 and not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("sha256 must be 64 hexadecimal characters")
    try:
        size_gb = float(payload.get("size_gb") or 0.0)
    except (TypeError, ValueError) as exc:
        raise ValueError("size must be a number of GB") from exc
    if size_gb < 0 or size_gb != size_gb:
        raise ValueError("size must be a positive number of GB")
    if size_gb == 0:
        size_gb = _remote_size_gb(url)

    existing = all_models()
    if any(item["filename"].lower() == filename.lower() for item in existing):
        raise ValueError(f"{filename} is already used by another model")
    model_id = f"custom-{_slug(label)}"
    taken = {item["id"] for item in existing}
    if model_id in taken:
        suffix = 2
        while f"{model_id}-{suffix}" in taken:
            suffix += 1
        model_id = f"{model_id}-{suffix}"

    entry = {
        "id": model_id,
        "kind": kind,
        "label": label,
        "size_gb": size_gb,
        "min_tier": _default_tier(size_gb),
        "speed": "custom model · checked on demand",
        "url": url,
        "filename": filename,
        "sha256": sha256,
        "custom": True,
    }
    _save_registry([*custom_models(), entry])
    return entry


def remove_custom(model_id: str) -> dict:
    """Forget a custom model and delete the file it points at."""
    entry = next((item for item in custom_models() if item["id"] == model_id), None)
    if entry is None:
        raise KeyError("not a custom model")
    path = models_dir() / entry["filename"]
    active_paths = {getattr(SETTINGS, key, "") for key in ACTIVE_KEYS.values()}
    if str(path) in active_paths:
        raise ValueError("switch the pipeline to another model before removing this one")
    _save_registry([item for item in custom_models() if item["id"] != model_id])
    path.unlink(missing_ok=True)
    path.with_suffix(path.suffix + ".sha256").unlink(missing_ok=True)
    return {"ok": True, "removed": model_id}


def face_model_path() -> Path:
    """Where the face model lives once downloaded, configured or not.

    Framing reads this when framing.face_model is empty, so installing the
    model is enough to try it - nobody has to edit config.json.
    """
    entry = next((model for model in hardware.MODELS if model["kind"] == "face"), None)
    name = entry["filename"] if entry else "face_detection_yunet_2023mar.onnx"
    return models_dir() / name


def _tier_rank(tier: str) -> int:
    return {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4}.get(tier, 0)


def available_gb() -> float:
    """Free memory right now, after this app's own reserve."""
    return round(_available_gb(), 2)


def _available_gb() -> float:
    """Memory free right now. Falls back to half of total if the probe fails."""
    total, available = hardware.memory_gb()
    if available and available > 0.1:
        return available
    return total * 0.5 if total else 0.0


def _fits(size_gb: float) -> bool:
    """Does this model leave the machine usable?

    Not "fits in free minus a fixed reserve": on a busy box free memory is often
    already below the reserve, and a flat rule then claims a 150 MB model does not
    fit. A model may take at most 75% of what is free right now.
    """
    return size_gb <= _available_gb() * 0.75


def statuses(tier: str | None = None) -> list[ModelStatus]:
    if tier is None:
        tier = hardware.classify_tier(hardware.probe())
    active_paths = {getattr(SETTINGS, key, "") for key in ACTIVE_KEYS.values()}
    out: list[ModelStatus] = []
    for model in all_models():
        path = models_dir() / model["filename"]
        installed = path.exists() and path.stat().st_size > 1024
        out.append(
            ModelStatus(
                id=model["id"],
                kind=model["kind"],
                label=model["label"],
                size_gb=model["size_gb"],
                min_tier=model["min_tier"],
                speed=model["speed"],
                filename=model["filename"],
                installed=installed,
                active=str(path) in active_paths,
                fits=_fits(model["size_gb"]),
                path=str(path) if installed else "",
                tier_ok=_tier_rank(tier) >= _tier_rank(model["min_tier"]),
                custom=bool(model.get("custom")),
                sha256=str(model.get("sha256") or ""),
            )
        )
    return out


def find(model_id: str) -> dict | None:
    return next((m for m in all_models() if m["id"] == model_id), None)


def download(model_id: str, progress=None) -> dict:
    """Fetch one model into the app data directory, resuming a partial file."""
    model = find(model_id)
    if model is None:
        raise KeyError(f"unknown model: {model_id}")

    dest = models_dir() / model["filename"]
    if dest.exists() and dest.stat().st_size > 1024 and not (dest.with_suffix(dest.suffix + ".part").exists()):
        return _describe(model, dest, downloaded=False)

    def tick(fraction: float) -> None:
        if progress:
            progress("download", min(0.99, fraction), f"{model['filename']} {fraction * 100:.0f}%")

    path = hardware.download_model(model, models_dir(), progress=tick)
    digest = _digest(path)
    expected = str(model.get("sha256") or "").strip().lower()
    if expected and digest != expected:
        path.unlink(missing_ok=True)
        _sidecar(path).unlink(missing_ok=True)
        raise ValueError(
            f"checksum mismatch for {model['filename']}: expected {expected[:12]}..., "
            f"got {digest[:12]}..."
        )
    _record_hash(path, digest)
    if progress:
        progress("download", 1.0, "verifying")
    return _describe(model, path, downloaded=True)


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sidecar(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".sha256")


def _record_hash(path: Path, digest: str | None = None) -> None:
    """Record what we actually got.

    A custom entry may pin an upstream hash; that is enforced in ``download``.
    Everything else gets a local baseline, which detects a truncated or
    corrupted file on the next Check.
    """
    _sidecar(path).write_text(f"{digest or _digest(path)}  {path.name}\n", "utf-8")


def verify(path: Path) -> bool | None:
    """``True`` verified, ``False`` corrupt, ``None`` no recorded hash."""
    sidecar = path.with_suffix(path.suffix + ".sha256")
    if not sidecar.exists():
        return None
    expected = sidecar.read_text("utf-8").split()[0]
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest() == expected


def _whisper_load_test(path: Path) -> tuple[bool, str, bool]:
    """Actually load the model: a header check cannot catch a bad tensor layout."""
    cli = hardware.find_whisper_cli([models_dir().parent / "bin"])
    if not cli:
        return True, "whisper-cli is not installed, so the load test was skipped", True
    with tempfile.TemporaryDirectory(prefix="clipfactory-check-") as folder:
        wav = Path(folder) / "silence.wav"
        with wave.open(str(wav), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 16000)
        output = Path(folder) / "check"
        try:
            result = subprocess.run(
                [cli, "-m", str(path), "-f", str(wav), "-t", "1", "-np", "-otxt",
                 "-of", str(output)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            return False, f"could not run whisper-cli: {exc}", False
        transcript = output.with_suffix(".txt")
        if result.returncode == 0 and transcript.exists():
            return True, "model loaded and transcribed a one-second test tone", False
        lines = [line for line in (result.stderr or result.stdout).strip().splitlines() if line.strip()]
        detail = lines[-1] if lines else "no output"
        return False, f"whisper-cli exited {result.returncode}: {detail[:220]}", False


def verify_model(model_id: str) -> dict:
    """Check the file on disk, not just that its name is in the manifest.

    Three questions, in increasing cost: is there a plausible file here, does
    its header match the format the kind implies, and does the hash still match
    what was recorded (or pinned) when it was downloaded. For speech models a
    fourth check actually loads it in whisper-cli.
    """
    started = time.perf_counter()
    model = find(model_id)
    if model is None:
        raise KeyError(f"unknown model: {model_id}")
    path = models_dir() / model["filename"]
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str, skipped: bool = False) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "skipped": skipped})

    if not path.exists():
        add("file", False, "the file is not in the models folder")
        return {"id": model_id, "ok": False, "checks": checks,
                "took_ms": round((time.perf_counter() - started) * 1000)}
    size = path.stat().st_size
    if size <= 1024:
        add("file", False, f"the file is only {size} bytes")
        return {"id": model_id, "ok": False, "checks": checks,
                "took_ms": round((time.perf_counter() - started) * 1000)}
    add("file", True, f"{size / 1e6:.1f} MB, readable")

    with path.open("rb") as handle:
        head = handle.read(4)
    if model["kind"] in ("asr", "vad"):
        add("header", head in (b"lmgg", b"GGUF"),
            "ggml/GGUF header" if head in (b"lmgg", b"GGUF") else f"unexpected header {head!r}")
    elif model["kind"] == "llm":
        add("header", head == b"GGUF", "GGUF header" if head == b"GGUF" else f"unexpected header {head!r}")
    else:
        add("header", True, "ONNX has no fixed magic; file size is the signal here", skipped=True)

    sidecar = _sidecar(path)
    pinned = str(model.get("sha256") or "").strip().lower()
    recorded = ""
    if sidecar.exists():
        try:
            recorded = sidecar.read_text("utf-8").split()[0].lower()
        except (OSError, IndexError, ValueError):
            recorded = ""
    expected = pinned or recorded
    if expected:
        actual = _digest(path)
        source = "pinned checksum" if pinned else "recorded checksum"
        add("checksum", actual == expected,
            f"{source} matches" if actual == expected else f"{source} mismatch")
    else:
        add("checksum", True, "no checksum was recorded for this file", skipped=True)

    if model["kind"] == "asr":
        ok, detail, skipped = _whisper_load_test(path)
        add("load", ok, detail, skipped=skipped)

    return {
        "id": model_id,
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
        "bytes": size,
        "took_ms": round((time.perf_counter() - started) * 1000),
    }


def _describe(model: dict, path: Path, downloaded: bool) -> dict:
    return {
        "id": model["id"],
        "path": str(path),
        "filename": model["filename"],
        "bytes": path.stat().st_size if path.exists() else 0,
        "downloaded": downloaded,
    }


def activate(model_id: str) -> dict:
    """Make a model the active one for its kind, and persist that choice."""
    model = find(model_id)
    if model is None:
        raise KeyError(f"unknown model: {model_id}")
    key = ACTIVE_KEYS.get(model["kind"])
    if key is None:
        raise ValueError(f"model kind {model['kind']} cannot be activated")

    path = models_dir() / model["filename"]
    if not path.exists():
        raise FileNotFoundError("download the model before activating it")

    setattr(SETTINGS, key, str(path))
    save()

    warning = None
    if not _fits(model["size_gb"]):
        warning = (
            f"{model['label']} needs about {model['size_gb']} GB and only "
            f"{_available_gb():.1f} GB is free right now; runs may swap or fail."
        )
    return {"ok": True, "active": active(), "warning": warning}


def active() -> dict:
    return {
        "asr": SETTINGS.whisper_model_path,
        "vad": SETTINGS.vad_model_path,
        "llm": SETTINGS.llm_model_path,
        "whisper_cli": SETTINGS.whisper_cli,
        "llama_url": SETTINGS.llama_url,
    }


def save() -> Path:
    """Write settings back so activation survives a restart."""
    target = SETTINGS.data_dir / "config.json"
    payload = SETTINGS.to_json()
    payload["data_dir"] = str(SETTINGS.data_dir)
    target.write_text(json.dumps(payload, indent=2), "utf-8")
    return target


def summary() -> dict:
    # One probe: it shells out for GPU and memory info on Windows.
    profile = hardware.probe()
    tier = hardware.classify_tier(profile)
    items = statuses(tier)
    advice = hardware.advise(profile)
    installed = [item for item in items if item.installed]
    disk_used = 0
    for item in installed:
        try:
            disk_used += (models_dir() / item.filename).stat().st_size
        except OSError:
            pass
    return {
        "tier": tier,
        "models_dir": str(models_dir()),
        "available_gb": available_gb(),
        "reserve_gb": SETTINGS.hardware.reserve_ram_gb,
        "models": [item.to_dict() for item in items],
        "installed_count": len(installed),
        "total_count": len(items),
        "custom_count": sum(1 for item in items if item.custom),
        "disk_used_gb": round(disk_used / 1e9, 2),
        "active": active(),
        "whisper_cli": hardware.find_whisper_cli([models_dir() / ".." / "bin"]),
        "asr_ready": bool(
            hardware.find_whisper_cli([models_dir() / ".." / "bin"])
            and any(item.installed for item in items if item.kind == "asr")
        ),
        "recommended": {
            "asr": (advice.get("asr") or {}).get("id"),
            "llm": (advice.get("llm_scoring") or {}).get("id"),
        },
    }

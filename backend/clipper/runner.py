"""Run the optional scoring model for the user.

Without this module the scoring model is a llama-server the user starts by
hand and points CLIPPER_LLAMA_URL at. Here the app starts and stops the same
server itself: install llama-server from Programs, start it with the installed
scoring model, and stop it when the app exits. The manual address still works
and still wins when the environment sets it.
"""

from __future__ import annotations

import atexit
import logging
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

from . import tools
from .config import SETTINGS

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_PROCESS: subprocess.Popen | None = None
_PORT = 0
_MODEL = ""
_STATE = "stopped"  # stopped | starting | running | error
_ERROR = ""
_LOG_HANDLE = None


def _models() -> list[dict]:
    """Installed scoring models the runner can load."""
    from . import models

    out: list[dict] = []
    for model in models.all_models():
        if model.get("kind") != "llm":
            continue
        path = models.models_dir() / model["filename"]
        if path.exists() and path.stat().st_size > 1024:
            out.append(
                {
                    "id": model["id"],
                    "label": model["label"],
                    "filename": model["filename"],
                    "path": str(path),
                    "size_gb": model.get("size_gb", 0),
                }
            )
    return out


def _chosen_model(model_id: str = "") -> dict | None:
    available = _models()
    if model_id:
        return next((m for m in available if m["id"] == model_id), None)
    configured = (SETTINGS.llm_model_path or "").strip()
    if configured:
        match = next((m for m in available if Path(m["path"]) == Path(configured)), None)
        if match:
            return match
        if Path(configured).exists():
            return {
                "id": "",
                "label": Path(configured).name,
                "path": configured,
                "filename": Path(configured).name,
                "size_gb": 0,
            }
    return available[0] if available else None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _alive() -> bool:
    return _PROCESS is not None and _PROCESS.poll() is None


def _remember_url(url: str, clear: bool = False) -> None:
    """Keep config.json in step with the address the managed runner owns."""
    if os.environ.get("CLIPPER_LLAMA_URL"):
        return
    if clear and SETTINGS.llama_url != url:
        return
    SETTINGS.llama_url = "" if clear else url
    from . import models as model_manager

    model_manager.save()


def status() -> dict:
    return {
        "state": _STATE,
        "running": _alive(),
        "installed": bool(tools.resolve("llama")),
        "url": f"http://127.0.0.1:{_PORT}" if _PORT else "",
        "model": Path(_MODEL).name if _MODEL else "",
        "error": _ERROR,
        "models": [
            {key: model[key] for key in ("id", "label", "filename", "size_gb")}
            for model in _models()
        ],
        "automatic_install": tools.automatic_install_supported(),
    }


def start(model_id: str = "", wait_s: float = 20.0) -> dict:
    """Start llama-server with an installed scoring model."""
    global _PROCESS, _PORT, _MODEL, _STATE, _ERROR, _LOG_HANDLE
    with _LOCK:
        if _alive():
            return status()
        binary = tools.resolve("llama")
        if not binary:
            raise RuntimeError(
                "llama-server is not installed. Install it in Programs (This computer), "
                "or run llama-server yourself and set the address below."
            )
        model = _chosen_model(model_id)
        if model is None:
            raise RuntimeError("No scoring model is installed. Download one in Models first.")
        _PORT = _free_port()
        _MODEL = model["path"]
        _ERROR = ""
        _STATE = "starting"
        log_path = SETTINGS.data_dir / "logs" / "llama-server.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        _LOG_HANDLE = log_path.open("ab")
        args = [
            binary,
            "-m",
            _MODEL,
            "--host",
            "127.0.0.1",
            "--port",
            str(_PORT),
            "-c",
            "4096",
        ]
        creation = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            _PROCESS = subprocess.Popen(
                args,
                stdout=_LOG_HANDLE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=creation,
            )
        except OSError as exc:
            _STATE = "error"
            _ERROR = f"Could not start llama-server: {exc}"
            raise RuntimeError(_ERROR) from exc
        logger.info("scoring runner started on 127.0.0.1:%s with %s", _PORT, _MODEL)
        url = f"http://127.0.0.1:{_PORT}"

    from .llm.scorer import probe_runner

    ready = False
    deadline = time.time() + max(1.0, wait_s)
    while _alive() and time.time() < deadline and not ready:
        ready = bool(probe_runner(url, timeout=1.0).get("reachable"))
        if not ready:
            time.sleep(0.5)
    with _LOCK:
        if not _alive():
            _STATE = "error"
            _ERROR = "llama-server stopped while loading the model. Check the log."
        elif ready:
            _STATE = "running"
            _ERROR = ""
        else:
            # A large model loads slowly; status() keeps saying starting until it answers.
            _STATE = "starting"
    if _alive():
        _remember_url(url)
    return status()


def stop() -> dict:
    global _PROCESS, _PORT, _STATE, _ERROR, _LOG_HANDLE, _MODEL
    with _LOCK:
        process = _PROCESS
        url = f"http://127.0.0.1:{_PORT}" if _PORT else ""
        _PROCESS = None
        _STATE = "stopped"
        _ERROR = ""
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if _LOG_HANDLE is not None:
            try:
                _LOG_HANDLE.close()
            except OSError:
                pass
            _LOG_HANDLE = None
        _PORT = 0
        _MODEL = ""
    if url:
        _remember_url(url, clear=True)
    return status()


def refresh_state() -> None:
    """Update 'starting' -> 'running' when the model finishes loading."""
    global _STATE, _ERROR
    if _STATE != "starting" or not _PORT:
        return
    if not _alive():
        with _LOCK:
            _STATE = "error"
            _ERROR = "llama-server stopped while loading the model. Check the log."
        return
    from .llm.scorer import probe_runner

    if probe_runner(f"http://127.0.0.1:{_PORT}", timeout=0.6).get("reachable"):
        with _LOCK:
            _STATE = "running"
            _ERROR = ""


atexit.register(stop)

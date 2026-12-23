"""What the app remembers between launches.

The workspace layout and the selected source live in ``localStorage``, which is
per-origin: the same install opens as ``localhost:8756``, ``127.0.0.1:8756`` and
the Electron shell, and each one saw a different "fresh" app. This module keeps
the parts that describe *what you were doing* in the app database instead, so
they follow the install rather than the URL.

It deliberately does not duplicate the learner (``learn/``): decisions, the
personal ranker and the style profile already persist there. This is the
session layer - which source, which clip, which tab - plus the handful of
explicit preferences a person sets rather than ones inferred from behaviour.
"""

from __future__ import annotations

import time
from typing import Any

from . import db

KEY = "session"

# Bumped when the stored shape changes incompatibly; older payloads then read
# as an empty session instead of crashing on a missing field.
SCHEMA = 1

DEFAULTS: dict[str, Any] = {
    "source_id": "",
    "clip_id": "",
    "area": "clips",
    # Preferences a person states. Anything inferred lives in the learner.
    "preferences": {
        "clips_per_source": 10,
        "target_platform": "",
        "caption_style": "",
        "auto_analyze": False,
    },
}


def load() -> dict:
    """The remembered session, always a complete dict."""
    raw = db.get_state(KEY, {}) or {}
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        return {**DEFAULTS, "preferences": dict(DEFAULTS["preferences"])}
    prefs = raw.get("preferences") if isinstance(raw.get("preferences"), dict) else {}
    return {
        **DEFAULTS,
        **{k: v for k, v in raw.items() if k in DEFAULTS},
        "preferences": {**DEFAULTS["preferences"], **prefs},
    }


def save(patch: dict) -> dict:
    """Merge a partial update and return the whole session.

    Unknown keys are dropped rather than stored: the client is the only writer,
    but a stray key here would otherwise persist forever.
    """
    current = load()
    for key, value in (patch or {}).items():
        if key in DEFAULTS and key != "preferences":
            current[key] = value
    incoming = (patch or {}).get("preferences")
    if isinstance(incoming, dict):
        for key, value in incoming.items():
            if key in DEFAULTS["preferences"]:
                current["preferences"][key] = value
    db.set_state(KEY, {**current, "schema": SCHEMA, "updated_at": time.time()})
    return current


def remember_existing(source_id: str, clip_id: str = "") -> None:
    """Guard the stored ids against deletions. Called when the library is read.

    A remembered source that has been removed would otherwise send the next
    launch to a dead id; clearing it here keeps the restore honest.
    """
    current = load()
    if not current.get("source_id"):
        return
    if current["source_id"] == source_id:
        return
    if db.get_source(current["source_id"]) is None:
        save({"source_id": "", "clip_id": ""})

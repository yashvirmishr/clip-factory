"""How long an analysis will take, before it starts.

This is a first-order model, not a measurement. It exists because "Analyze" on a
two-hour VOD is a long commitment and the button said nothing about that.

Calibrated by running the real pipeline invocation (whisper.cpp ``small``, 720 s
chunks, Silero VAD, 12 threads) over three chunks of an actual two-hour-forty
Fortnite VOD on an idle 16-core machine:

    chunk at 1200 s    24.4 s    29.5x realtime     585 segments
    chunk at 4800 s    22.6 s    31.8x realtime
    chunk at 8400 s   111.1 s     6.5x realtime    1162 segments

The spread is the entire difficulty, and it is not noise. Transcription cost
tracks **how much is said**, not how long the video is: the slow chunk carries
exactly twice the transcript segments of the fast one. A single speed constant
would be wrong by roughly a factor of five on a stream like this, which is why
the answer is a band, and why a stream dense with talking is the case the band
has to survive.

The same chunk also took 204.7 s on a machine under load and 24 s idle, a
factor of eight, so any estimate is a promise about an idle machine. The band
below reflects that too.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

log = logging.getLogger(__name__)

# Measured throughput, seconds of audio per second of clock, 12 threads, idle.
# DENSE is the observed floor on a talk-heavy stretch; LIGHT the observed
# ceiling on a quiet one. The point estimate uses the density-weighted middle,
# because a whole stream averages out toward the middle rather than the floor.
DENSE_X = 6.5
LIGHT_X = 31.8
IDLE_X = 24.0

# Measured at 12 threads. Below that, throughput falls roughly with thread count.
REFERENCE_THREADS = 12

# Non-transcription work: audio extraction, alignment, windows, signals, gates,
# scoring and selection. The reference run put ~102 s of its 288 s here for a
# two-hour source; ffmpeg extraction dominates and scales with duration.
OVERHEAD_PER_MINUTE_S = 1.0

# Per-chunk whisper startup (model load). Measured at 1.4 s; a 720 s chunk
# means one load per 12 minutes of video.
CHUNK_SECONDS = 720.0
CHUNK_LOAD_S = 1.4

MODEL_COST = {
    "base": 0.45,
    "small": 1.0,
    "medium": 2.4,
    "large-v3-turbo": 3.2,
    "stub": 0.05,
}


# ---- self-calibration -------------------------------------------------
#
# The constants above are one machine on one day. Recording what each run
# actually took, against what was promised, lets the estimate follow the
# hardware it is really running on (a laptop unplugged, a machine busier than
# it was when calibrated) instead of drifting further wrong every month.

PREDICTIONS_KEY = "estimate_predictions"
# Bump when prediction bookkeeping changes; old entries are simply ignored.
PREDICTIONS_SCHEMA = 2
RATIOS_KEY = "estimate_ratios"
MAX_RATIOS = 12


def remember_prediction(source_id: str, seconds: float) -> None:
    """Keep what was promised for this source, so the run can be scored against it."""
    from . import db

    try:
        stored = db.get_state(PREDICTIONS_KEY, {}) or {}
    except Exception:  # noqa: BLE001 - a missing table must not break the API
        log.warning("could not read estimate predictions", exc_info=True)
        return
    if not isinstance(stored, dict):
        stored = {}
    stored[source_id] = {"seconds": float(seconds), "at": time.time(), "v": PREDICTIONS_SCHEMA}
    # Only the sources still in play matter; an unbounded dict would grow forever.
    if len(stored) > 40:
        newest = sorted(stored.items(), key=lambda kv: kv[1].get("at", 0))[-40:]
        stored = dict(newest)
    db.set_state(PREDICTIONS_KEY, stored)


def record_actual(source_id: str, actual_s: float) -> None:
    """Score a finished run against the prediction made before it started."""
    from . import db

    if actual_s <= 0:
        return
    try:
        stored = db.get_state(PREDICTIONS_KEY, {}) or {}
    except Exception:  # noqa: BLE001
        return
    promised = stored.get(source_id) if isinstance(stored, dict) else None
    if not isinstance(promised, dict):
        return
    predicted = float(promised.get("seconds") or 0)
    if predicted <= 0:
        return
    ratios = db.get_state(RATIOS_KEY, []) or []
    if not isinstance(ratios, list):
        ratios = []
    ratios.append(round(actual_s / predicted, 3))
    db.set_state(RATIOS_KEY, ratios[-MAX_RATIOS:])
    stored.pop(source_id, None)
    db.set_state(PREDICTIONS_KEY, stored)


def calibration_factor() -> float:
    """Median of how wrong recent predictions were, clamped to something sane.

    The median rather than the mean so one interrupted run cannot swing every
    future estimate; the clamp so a pathological sample cannot either.
    """
    from . import db

    try:
        ratios = db.get_state(RATIOS_KEY, []) or []
    except Exception:  # noqa: BLE001
        return 1.0
    if not isinstance(ratios, list):
        return 1.0
    usable = sorted(float(r) for r in ratios if isinstance(r, (int, float)) and r > 0)
    if not usable:
        return 1.0
    mid = len(usable) // 2
    median = usable[mid] if len(usable) % 2 else (usable[mid - 1] + usable[mid]) / 2
    return max(0.4, min(4.0, median))


def model_key(name: str) -> str:
    """Map a model filename to a cost key.

    Files are named like ``ggml-small.bin`` or ``ggml-large-v3-turbo-q5_0.bin``;
    anything unrecognised is treated as ``small`` so the estimate stays honest
    rather than collapsing to zero.
    """
    stem = Path(name or "").name.lower()
    if "stub" in stem:
        return "stub"
    for key in ("large-v3-turbo", "medium", "small", "base"):
        if key in stem:
            return key
    return "small"


def estimate(
    duration_s: float,
    *,
    cores: int,
    model_name: str = "",
    asr_backend: str = "whisper.cpp",
    has_audio: bool = True,
    transcript_cached: bool = False,
    calibration: float = 1.0,
) -> dict:
    """Seconds of wall clock, plus the assumptions that produced them."""
    duration_s = max(1.0, float(duration_s))
    key = "stub" if asr_backend == "stub" else model_key(model_name)
    cost = MODEL_COST.get(key, MODEL_COST["small"])
    threads = max(1, int(cores) - 4)
    thread_penalty = max(1.0, REFERENCE_THREADS / max(1, min(threads, REFERENCE_THREADS)))

    overhead = OVERHEAD_PER_MINUTE_S * (duration_s / 60.0)
    loads = CHUNK_LOAD_S * max(1.0, duration_s / CHUNK_SECONDS) * cost

    def transcribe(speed: float) -> float:
        if transcript_cached or not has_audio:
            return 0.0
        return duration_s / speed * cost * thread_penalty

    # Everything below is in model units; the calibration is the measured
    # correction for this machine and is applied once, at the end.
    point = (overhead + loads + transcribe(IDLE_X)) * calibration
    # The band is asymmetric because the tail is: a dense stream is far slower
    # than the midpoint, while nothing runs much faster than the light ceiling.
    low = (overhead + loads + transcribe(LIGHT_X)) * calibration
    high = (overhead + loads + transcribe(DENSE_X)) * calibration
    return {
        "seconds": round(point, 1),
        "low": round(min(low, point), 1),
        "high": round(max(high, point), 1),
        "assumptions": {
            "model": key,
            "threads": threads,
            "transcript_cached": bool(transcript_cached),
            "asr_backend": asr_backend,
            "multiplier_vs_realtime": round(duration_s / point, 1) if point > 0 else 0.0,
            "measured_speed_x": {"light": LIGHT_X, "typical": IDLE_X, "dense": DENSE_X},
        },
    }

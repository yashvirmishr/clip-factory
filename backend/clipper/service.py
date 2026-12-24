"""Orchestration: the analysis pipeline as one resumable function.

Each stage writes its artifact to disk keyed by source id, so re-running an
analysis is free and a crash mid-way only loses the stage that was in flight.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from . import db, personal, policy
from .config import SETTINGS
from .domain import (
    AnalysisResult,
    ClipCandidate,
    GateResult,
    LLMJudgement,
    SourceInfo,
    WindowFeatures,
    clip_id,
    stable_id,
)
from .lang import normalise, script_for_language
from .learn import LEARNER
from .llm import resolve_scorer
from .pipeline.align import WordIndex, flat_words, refine_words
from .pipeline.asr import StubASR, resolve_backend
from .pipeline.gates import evaluate_gates
from .pipeline.media import (
    FFMPEG,
    compute_features,
    extract_audio,
    load_peaks,
    peak_pyramid,
    probe,
)
from .pipeline.scenes import cuts_for
from .pipeline.scorecard import build_scorecard, grounding_ratio, reel_quality
from .pipeline.select import diversify_order, select_clips
from .pipeline.signals import (
    blend_with_llm,
    fuse,
    load_chat_rate,
    normalise_signals,
    raw_signals,
    window_features,
)
from .pipeline.windows import Window, build_windows, snap_windows
from .textvec import cosine, starts_with_deictic, vector

Progress = Callable[[str, float, str, list[str] | None], None]


def _noop(*_args, **_kwargs) -> None:  # pragma: no cover
    return


def worker_threads() -> int:
    cpus = os.cpu_count() or 4
    return max(1, cpus - SETTINGS.hardware.reserve_threads)


def ingest(
    path: str | Path,
    name: str | None = None,
    progress: Progress | None = None,
) -> SourceInfo:
    """Register a source. A URL is fetched first, into the app media folder."""
    from .pipeline import fetch

    origin = str(path).strip() if fetch.is_url(path) else ""
    if fetch.is_url(path):
        def download(fraction: float, detail: str) -> None:
            if progress:
                progress("download", fraction, detail)

        fetched = fetch.fetch(str(path), SETTINGS.media_dir(), progress=download)
        path = fetched.path
        name = name or fetched.title
        if progress:
            progress("download", 1.0, f"{fetched.title[:60]}")

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"not found: {path}")
    info = probe(path)
    source_id = stable_id(path.resolve(), info["size_bytes"], round(info["duration"], 2))
    return db.upsert_source(
        SourceInfo(
            id=source_id,
            name=name or path.name,
            path=str(path.resolve()),
            duration=info["duration"],
            width=info["width"],
            height=info["height"],
            fps=info["fps"],
            has_audio=info["has_audio"],
            size_bytes=info["size_bytes"],
            origin_url=origin,
        )
    )


def forget(source: SourceInfo, delete_file: bool = False) -> dict:
    """Remove a source from the library, optionally deleting managed media.

    Only files inside the app media folder are ever deleted. A source the user
    imported from their own drive is always left alone, because the app cannot
    know whether another project still needs it.
    """
    warnings: list[str] = []
    file_deleted = False
    resolved = Path(source.path).resolve()
    if delete_file:
        media_root = SETTINGS.media_dir().resolve()
        if not resolved.is_relative_to(media_root):
            warnings.append(
                "The media file is outside the app's media folder, so it was left in place."
            )
        elif not resolved.is_file():
            warnings.append("The media file was already gone.")
        else:
            try:
                resolved.unlink()
                file_deleted = True
            except OSError as exc:
                warnings.append(f"The media file could not be deleted: {exc}")

    # Thumbnails, the proxy, chat and subtitles all live under this folder.
    folder = SETTINGS.artifacts_dir() / source.id
    if folder.exists():
        try:
            shutil.rmtree(folder)
        except OSError as exc:
            warnings.append(f"Some preview files could not be removed: {exc}")

    db.delete_source(source.id)
    return {
        "id": source.id,
        "deleted": True,
        "file_deleted": file_deleted,
        "warnings": warnings,
    }


def relink(source: SourceInfo, path: str | Path) -> SourceInfo:
    """Point a source at a moved copy without throwing its analysis away."""
    target = Path(path).expanduser()
    if not target.is_file():
        raise FileNotFoundError(f"not found: {target}")
    info = probe(target)
    if source.duration > 0:
        tolerance = max(2.0, source.duration * 0.01)
        if abs(info["duration"] - source.duration) > tolerance:
            raise ValueError(
                f"That file is {info['duration']:.1f} s long; this source was "
                f"analysed as {source.duration:.1f} s. Relink the original file, "
                "or add the new one as its own source."
            )
    db.update_source_path(source.id, str(target.resolve()), info["size_bytes"])
    return db.get_source(source.id) or source


CHAT_FILE = "chat.json"

# Where transcription sits on the overall progress bar.
#
# The numbers elsewhere in analyze() are not evenly spaced on purpose: each one
# is a measured share of the reference run in docs/perf-baseline.md, where
# transcription took 186 s of 288 s and window building 80 s. A bar that gave
# transcription a quarter of the track would sit motionless through most of the
# job, which reads as a hang rather than as progress.
TRANSCRIBE_SPAN = (0.07, 0.72)
PROXY_FILE = "preview.mp4"

def snippet(text: str, limit: int = 88) -> str:
    """One collapsed line of transcript, for quoting in the activity feed."""

    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "\u2026"


def format_span(seconds: float) -> str:
    """Human clock for the activity feed: 1:05:09, or 12:30 under an hour."""

    total = int(max(0.0, seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def proxy_path_for(source: SourceInfo) -> Path:
    return artifacts_for(source.id) / PROXY_FILE


def proxy_playable(path: Path) -> bool:
    """Is this a finished, seekable MP4 rather than a half-written one?

    A killed encode leaves a file with frames and no index: it looks like a
    preview on disk and fails to decode in the browser, so presence is not
    enough. ffprobe opening it proves the moov atom made it.
    """
    try:
        if path.stat().st_size < 10_000:
            return False
        return probe(path)["duration"] > 0
    except Exception:  # MediaError, OSError, a truncated box
        return False


def build_proxy(source: SourceInfo, progress: Progress | None = None) -> Path:
    """A 720p browsing copy, so the monitor and thumbnails never seek a 20 GB master.

    The renderer keeps reading the master; this file exists only for the player.
    """

    out = proxy_path_for(source)
    if proxy_playable(out):
        return out
    if progress:
        progress("proxy", 0.1, "720p preview copy")
    # Encode to a temporary name and rename when it is whole: an interrupted run
    # must never leave a file that the next run (or the player) trusts.
    partial = out.with_suffix(".part.mp4")
    partial.unlink(missing_ok=True)
    result = subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-i", source.path,
            "-vf", "scale=-2:720",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            "-f", "mp4",
            str(partial),
        ],
        capture_output=True,
        text=True,
        timeout=3600,
    )
    if result.returncode != 0 or not proxy_playable(partial):
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"could not build a preview copy: {result.stderr.strip()[:300]}")
    try:
        os.replace(partial, out)
    except OSError:
        # Windows refuses the rename while a player holds the old file open;
        # serve the new encode under its temporary name instead of failing.
        out = partial
    if progress:
        progress("proxy", 1.0, "preview ready")
    return out


def chat_path_for(source: SourceInfo) -> Path | None:
    """The stored chat replay for a source, if one was fetched or dropped in."""
    path = artifacts_for(source.id) / CHAT_FILE
    return path if path.exists() else None


def chat_status(source: SourceInfo) -> dict:
    """Whether this source has chat, and where it would come from."""
    from .pipeline import chat as chatmod

    path = chat_path_for(source)
    offsets = chatmod.read_offsets(path) if path else []
    info = chatmod.coverage(offsets, source.duration)
    info["available"] = bool(offsets)
    info["origin_url"] = source.origin_url
    info["twitch_vod"] = chatmod.vod_id(source.origin_url or "")
    return info


def fetch_chat(
    source: SourceInfo,
    url: str | None = None,
    progress: Progress | None = None,
) -> dict:
    """Download the chat replay for this source and store it as an artifact."""
    from .pipeline import chat as chatmod

    target = url or source.origin_url
    video_id = chatmod.vod_id(target or "")
    if not video_id:
        raise chatmod.ChatError(
            "chat replay only exists for Twitch VODs - give a twitch.tv/videos/<id> URL"
        )

    def report(fraction: float, detail: str) -> None:
        if progress:
            progress("chat", fraction, detail)

    info = chatmod.fetch(target, artifacts_for(source.id) / CHAT_FILE, progress=report,
                         client=None, max_comments=chatmod.MAX_COMMENTS)
    info["available"] = True
    return info


def artifacts_for(source_id: str) -> Path:
    out = SETTINGS.artifacts_dir() / source_id
    out.mkdir(parents=True, exist_ok=True)
    return out


ORIGIN_FILE = "origin.json"
SUBTITLE_DIR = "subtitles"


def subtitles_dir(source: SourceInfo) -> Path:
    out = artifacts_for(source.id) / SUBTITLE_DIR
    out.mkdir(parents=True, exist_ok=True)
    return out


def stored_subtitles(source: SourceInfo) -> list[dict]:
    """Caption tracks already on disk, with cue counts read cheaply."""
    folder = subtitles_dir(source)
    out: list[dict] = []
    for path in sorted(folder.glob("*.vtt")):
        try:
            text = path.read_text("utf-8", errors="replace")
        except OSError:
            continue
        out.append(
            {
                "language": path.stem,
                "path": str(path),
                "cues": text.count("-->"),
                "bytes": path.stat().st_size,
            }
        )
    return out


def fetch_subtitles(
    source: SourceInfo,
    language: str,
    automatic: bool = False,
    progress: Progress | None = None,
) -> dict:
    """Download one caption track for a URL source and keep it with the artifacts."""
    from .pipeline import fetch as fetchmod

    if not source.origin_url:
        raise ValueError("this source was not imported from a URL")
    if progress:
        progress("subtitles", 0.15, f"captions: {language}")
    path = fetchmod.fetch_subtitles(
        source.origin_url, language, automatic, subtitles_dir(source)
    )
    if progress:
        progress("subtitles", 1.0, path.name)
    return {
        "path": str(path),
        "language": path.stem,
        "cues": path.read_text("utf-8", errors="replace").count("-->"),
    }


def store_preview(source: SourceInfo, preview: dict) -> None:
    target = artifacts_for(source.id) / ORIGIN_FILE
    target.write_text(json.dumps(preview, indent=2), "utf-8")


def stored_preview(source: SourceInfo) -> dict | None:
    path = artifacts_for(source.id) / ORIGIN_FILE
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def ensure_audio_artifacts(source: SourceInfo, progress: Progress) -> tuple[Path, Path]:
    work = artifacts_for(source.id)
    wav = work / "audio.wav"
    peaks = work / "peaks.npz"
    progress("audio", 0.02, "extracting 16 kHz mono")
    extract_audio(source.path, wav, SETTINGS.audio)
    if not peaks.exists():
        progress("audio", 0.05, "building peak pyramid")
        np.savez_compressed(peaks, **peak_pyramid(wav))
    return wav, peaks


def transcript_cache_path(
    source: SourceInfo,
    language: str,
    translate: bool,
    subtitle_path: str | Path | None,
    backend: str = "",
) -> Path:
    """One cache file per (language, model, engine, mode, subtitle).

    The old `transcript.json` was language-blind: running Hindi after English
    returned the English words with no sign that it had done so. The engine is
    part of the key for the same reason: a stub run must never reuse a real
    whisper transcript, or a forced stub analysis silently reports real words.
    """

    model = Path(SETTINGS.whisper_model_path or "").stem or "none"
    subtitle = "none"
    if subtitle_path:
        candidate = Path(subtitle_path)
        try:
            subtitle = stable_id(str(candidate.resolve()), candidate.stat().st_mtime)
        except OSError:
            subtitle = stable_id(str(candidate))
    mode = "tr" if translate else "orig"
    engine = "".join(ch if ch.isalnum() else "-" for ch in backend.strip().lower()) or "auto"
    return artifacts_for(source.id) / (
        f"transcript.{normalise(language)}.{model}.{engine}.{mode}.{subtitle}.json"
    )


def _transcribe(
    source: SourceInfo,
    wav: Path,
    subtitle_path: str | Path | None,
    progress: Progress,
    duration: float,
    language: str = "auto",
    translate: bool = False,
    facts: list[str] | None = None,
):
    from .hardware import find_whisper_cli

    backend = resolve_backend(
        whisper_cli=SETTINGS.whisper_cli or find_whisper_cli([SETTINGS.data_dir / "bin"]),
        whisper_model=SETTINGS.whisper_model_path,
        vad_model=SETTINGS.vad_model_path,
        subtitle_path=subtitle_path,
        threads=worker_threads(),
        language=language,
        translate=translate,
    )
    # Transcription dominates the wall clock on a long source (~65% of the
    # reference run), so it owns most of the bar. Reporting each finished chunk
    # keeps it moving instead of sitting still for ten minutes.
    span_start, span_end = TRANSCRIBE_SPAN

    def on_chunk(done: int, total: int) -> None:
        fraction = done / max(1, total)
        # Transcription is the long silence in the middle of a run. One line per
        # finished chunk turns it into a visible tally of how much of the video
        # has actually been listened to, which is more reassuring than a bar
        # that creeps by a few percent every forty seconds.
        if facts is not None:
            # The backend owns the chunk length; asking it keeps the tally
            # honest if that ever changes.
            chunk_s = getattr(backend, "chunk_seconds", 720.0) or 720.0
            listened = min(duration, done * chunk_s)
            facts.append(
                f"listened to {format_span(listened)} of {format_span(duration)} ({done}/{total} chunks)"
            )
        progress(
            "transcribe",
            span_start + (span_end - span_start) * fraction,
            f"transcribed {done}/{total} chunks",
            facts,
        )

    progress("transcribe", span_start, f"backend: {backend.name}", facts)
    cache = transcript_cache_path(
        source,
        language,
        translate,
        subtitle_path,
        getattr(backend, "cache_key", backend.name),
    )
    if cache.exists():
        try:
            payload = json.loads(cache.read_text("utf-8"))
            from .domain import Utterance

            utterances = [Utterance.model_validate(u) for u in payload["utterances"]]
            return (
                utterances,
                payload.get("asr_backend", backend.name),
                payload.get("language", normalise(language)),
            )
        except (KeyError, ValueError, OSError):
            pass

    if isinstance(backend, StubASR):
        result = backend.transcribe(duration=duration)
    else:
        if hasattr(backend, "build_command"):
            try:
                wav_size = wav.stat().st_size
            except OSError:
                wav_size = 0
            result = backend.transcribe(
                wav,
                artifacts_for(source.id),
                on_chunk=on_chunk,
                resume_key=stable_id(cache.name, wav_size),
            )
        else:
            result = backend.transcribe()

    # Write through a temp file so a crash cannot leave a half-written cache
    # that a later run would read as a complete transcript.
    temp_cache = cache.with_name(cache.name + ".tmp")
    temp_cache.write_text(
        json.dumps(
            {
                "asr_backend": result.backend,
                "language": result.language or normalise(language),
                "model": Path(SETTINGS.whisper_model_path or "").name,
                "translate": translate,
                "subtitle_path": str(subtitle_path or ""),
                "utterances": [u.model_dump() for u in result.utterances],
            }
        ),
        "utf-8",
    )
    os.replace(temp_cache, cache)
    progress("transcribe", span_end, f"{len(result.utterances)} utterances", facts)
    return result.utterances, result.backend, result.language or normalise(language)


def build_shortlist(candidates: list[ClipCandidate], budget: int) -> list[ClipCandidate]:
    """Top candidates by signal score, pre-deduplicated.

    Without this the scoring budget is spent on five variations of the same
    moment, which starves the final selection after overlap rejection.
    """
    ordered = sorted(candidates, key=lambda c: c.fused, reverse=True)
    picked: list[ClipCandidate] = []
    vectors: list[np.ndarray] = []
    for candidate in ordered:
        if len(picked) >= budget:
            break
        if candidate.blocked:
            continue
        v = vector(candidate.text)
        if any(cosine(v, other) >= SETTINGS.gates.dedupe_cosine for other in vectors):
            continue
        if any(
            max(0.0, min(candidate.end, p.end) - max(candidate.start, p.start))
            / max(1e-6, min(candidate.end - candidate.start, p.end - p.start))
            > SETTINGS.gates.max_overlap_ratio
            for p in picked
        ):
            continue
        picked.append(candidate)
        vectors.append(v)
    return picked


ANALYSIS_CHECKPOINT = "analysis-checkpoint.json"


def _file_stamp(value: str | Path | None) -> str:
    if not value:
        return "none"
    path = Path(value)
    try:
        stat = path.stat()
        return f"{path.name}:{stat.st_size}:{int(stat.st_mtime)}"
    except OSError:
        return f"{path.name}:missing"


def _analysis_signature(
    source: SourceInfo,
    *,
    language: str,
    translate: bool,
    subtitle_path: str | Path | None,
    chat_path: str | Path | None,
    limit: int,
) -> str:
    """Identity of a run's inputs; a checkpoint is reused only when it matches."""
    from .llm.prompts import SYSTEM_PROMPT

    return stable_id(
        "analysis-checkpoint-v1",
        source.id,
        f"{float(source.duration):.3f}",
        int(source.size_bytes or 0),
        language,
        bool(translate),
        int(limit),
        _file_stamp(subtitle_path),
        _file_stamp(chat_path),
        Path(SETTINGS.whisper_model_path or "").name,
        Path(SETTINGS.vad_model_path or "").name,
        Path(SETTINGS.llm_model_path or "").name,
        stable_id(SYSTEM_PROMPT),
        policy.active().version,
    )


def _write_checkpoint(path: Path, payload: dict) -> None:
    """Best-effort atomic checkpoint write."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False), "utf-8")
        os.replace(temp, path)
    except OSError:
        pass


def _read_analysis_checkpoint(path: Path, signature: str) -> dict | None:
    try:
        payload = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if payload.get("version") != 1 or payload.get("signature") != signature:
        return None
    if not payload.get("scored"):
        return None
    try:
        for item in payload["scored"]:
            ClipCandidate.model_validate(item)
        for item in (payload.get("judgements") or {}).values():
            LLMJudgement.model_validate(item)
    except Exception:  # noqa: BLE001 - an incompatible checkpoint just means a fresh run
        return None
    return payload


def _prepare_analysis(
    source: SourceInfo,
    *,
    subtitle_path: str | Path | None,
    chat_path: Path,
    language: str,
    translate: bool,
    progress: Progress,
    report: Callable[[str, float, str], None],
    note: Callable[[str], None],
    facts: list[str],
) -> tuple[list[ClipCandidate], str, str, list[str], float]:
    """Run audio -> transcript -> windows -> signals -> gates."""
    warnings: list[str] = []
    wav, peaks_path = ensure_audio_artifacts(source, progress)

    report("audio", 0.065, "computing energy / flux / zcr")
    analysis = compute_features(wav, SETTINGS.audio)
    speech_frames = int(analysis.mask.sum()) if analysis.mask.size else 0
    speech_pct = 100.0 * speech_frames / max(1, analysis.mask.size)
    note(f"{speech_pct:.0f}% of the audio track is speech")

    utterances, asr_backend, detected_language = _transcribe(
        source, wav, subtitle_path, progress, source.duration,
        language=language, translate=translate, facts=facts,
    )
    # Gates judge script against what the transcript actually turned out to be.
    expected_script = script_for_language(detected_language or language)
    if asr_backend == "stub":
        warnings.append(
            "No ASR available - ran with the deterministic stub transcript. "
            "Install whisper.cpp (or import an .srt) for real results."
        )

    spoken = sum(len(u.text.split()) for u in utterances)
    note(f"{spoken:,} words in {len(utterances):,} utterances, heard as {detected_language or language}")

    report("align", 0.73, "refining word timings")
    all_words = refine_words(flat_words(utterances), analysis)

    report("windows", 0.78, "building sentence-aligned windows")
    windows = build_windows(utterances, SETTINGS.windows)
    note(f"{len(windows):,} sentence-aligned moments")
    if windows:
        # Snapping is cosmetic: it moves edges onto real edits so a clip does not
        # open mid-transition. When detection finds nothing (audio-only sources,
        # no keyframes) the windows pass through untouched.
        cuts = cuts_for(source.path, SETTINGS.scenes, source.duration)
        if cuts:
            windows = snap_windows(
                windows,
                utterances,
                cuts,
                SETTINGS.scenes.snap_tolerance_s,
                SETTINGS.windows.min_s,
                SETTINGS.windows.max_s,
            )
            report("windows", 0.80, f"snapped to {len(cuts)} scene cuts")
    if not windows:
        warnings.append("No speech found above the window threshold.")
        return [], asr_backend, detected_language, warnings, 0.0

    chat = load_chat_rate(chat_path, source.duration)
    available = {"audio", "excitement", "speech", "hook_lexicon"}
    if chat is not None:
        available.add("chat")
    else:
        if chat_path is not None:
            # A file was there but nothing usable came out of it.
            warnings.append("Chat replay was empty or too sparse - chat weight redistributed.")
        else:
            warnings.append("No chat replay - chat weight redistributed to other signals.")

    report("signals", 0.88, f"scoring {len(windows)} windows")
    raw: dict[str, list[float]] = {k: [] for k in ("audio", "excitement", "chat", "speech", "hook_lexicon")}
    features_list: list[WindowFeatures] = []
    words_by_window: list[list] = []
    word_index = WordIndex(all_words)
    for window in windows:
        words = word_index.between(window.start, window.end)
        feats = window_features(
            window.text, window.start, window.end,
            [w.prob for w in words], analysis,
        )
        features_list.append(feats)
        words_by_window.append(words)
        signals = raw_signals(feats, analysis, chat)
        for key in raw:
            raw[key].append(signals[key])

    normalised = normalise_signals(raw, available)
    scored: list[ClipCandidate] = []
    for window, feats, sig, words in zip(windows, features_list, normalised, words_by_window, strict=False):
        fused = fuse(sig, SETTINGS.weights, available)
        window.starts_with_deictic = starts_with_deictic(window.text) is not None
        scored.append(
            ClipCandidate(
                id=clip_id(source.id, window.start, window.end),
                source_id=source.id,
                start=window.start,
                end=window.end,
                text=window.text,
                words=words,
                signals=sig,
                fused=fused,
                features=feats,
            )
        )

    # ---- gates ---------------------------------------------------------
    report("gates", 0.90, "applying quality gates")
    for candidate, window, feats, words in zip(scored, windows, features_list, words_by_window, strict=False):
        gates = evaluate_gates(
            window, feats, words, SETTINGS.gates, source.duration, expected_script
        )
        candidate.gates = gates
        candidate.blocked = any(not g.passed and g.severity == "block" for g in gates)
    passed_gates = sum(1 for c in scored if not c.blocked)
    note(f"{passed_gates:,} of {len(scored):,} survived the gates")
    return scored, asr_backend, detected_language, warnings, float(analysis.duration)


def analyze(
    source: SourceInfo,
    *,
    subtitle_path: str | Path | None = None,
    chat_path: str | Path | None = None,
    limit: int = 10,
    progress: Progress | None = None,
    force: bool = False,
    language: str = "auto",
    translate: bool = False,
) -> AnalysisResult:
    progress = progress or _noop
    warnings: list[str] = []
    started_at = time.perf_counter()
    # Everything the run has actually learned about this video, newest last. A
    # progress bar can only say how far along a stage is; these are the facts a
    # person wants while waiting (how many words, how many moments, how many
    # survived the gates), and they are free to collect - all of it is already
    # computed below.
    facts: list[str] = []
    latest = {"stage": "", "pct": 0.0, "detail": ""}

    def report(stage: str, pct: float, detail: str = "") -> None:
        """Every progress call goes through here so a fact can be attached."""
        latest.update(stage=stage, pct=pct, detail=detail)
        progress(stage, pct, detail, facts)

    def note(line: str) -> None:
        """Record a fact and push it out immediately, without moving the bar."""
        facts.append(line)
        report(latest["stage"], latest["pct"], latest["detail"])

    if not force:
        cached = db.get_analysis(source.id)
        if cached is not None:
            progress("cached", 1.0, "using cached analysis")
            return cached

    effective_chat_path = Path(chat_path) if chat_path is not None else chat_path_for(source)
    signature = _analysis_signature(
        source,
        language=language,
        translate=translate,
        subtitle_path=subtitle_path,
        chat_path=effective_chat_path,
        limit=limit,
    )
    checkpoint_path = artifacts_for(source.id) / ANALYSIS_CHECKPOINT
    saved = _read_analysis_checkpoint(checkpoint_path, signature)
    judgements: dict[str, dict] = {}
    if saved is not None:
        scored = [ClipCandidate.model_validate(item) for item in saved["scored"]]
        asr_backend = str(saved.get("asr_backend") or "unknown")
        detected_language = str(saved.get("language") or language)
        warnings = list(saved.get("warnings") or [])
        duration_value = float(saved.get("duration_s") or 0.0)
        judgements = dict(saved.get("judgements") or {})
        report("score", 0.88, f"resuming from checkpoint ({len(scored)} moments prepared)")
        note(f"resumed from checkpoint: {len(scored):,} moments already prepared")
    else:
        scored, asr_backend, detected_language, warnings, duration_value = _prepare_analysis(
            source,
            subtitle_path=subtitle_path,
            chat_path=effective_chat_path,
            language=language,
            translate=translate,
            progress=progress,
            report=report,
            note=note,
            facts=facts,
        )
        if not scored:
            empty = AnalysisResult(
                source=source,
                candidates=[],
                asr_backend=asr_backend,
                llm_backend="none",
                policy_version=policy.active().version,
                duration_s=0.0,
                language=normalise(detected_language or language),
                warnings=warnings,
            )
            db.save_analysis(empty)
            return empty
        _write_checkpoint(
            checkpoint_path,
            {
                "version": 1,
                "signature": signature,
                "scored": [c.model_dump(mode="json") for c in scored],
                "warnings": warnings,
                "asr_backend": asr_backend,
                "language": detected_language,
                "duration_s": duration_value,
                "judgements": {},
            },
        )

    # ---- LLM scoring on a diverse shortlist only -----------------------
    # Spend the prompt budget on distinct moments, and let selection draw only
    # from scored candidates - otherwise an unscored window whose raw signal
    # score beats a blended one can win a slot with no judgement behind it.
    scorer = resolve_scorer(SETTINGS.llama_url)
    profile = LEARNER.style_profile()
    shortlist = build_shortlist(scored, max(12, limit * 3))
    shortlisted_ids = {c.id for c in shortlist}
    note(f"judging the top {len(shortlist)} distinct moments")
    reused = sum(1 for c in shortlist if c.id in judgements)
    if reused:
        note(f"reused {reused} saved judgements from the checkpoint")

    for candidate in scored:
        if candidate.id not in shortlisted_ids:
            candidate.gates.append(
                GateResult(
                    id="not_shortlisted",
                    passed=False,
                    severity="warn",
                    detail="outside the scoring budget for this run",
                )
            )
            candidate.blocked = True

    for index, candidate in enumerate(shortlist):
        stored = judgements.get(candidate.id)
        if stored is not None:
            judgement = LLMJudgement.model_validate(stored)
            candidate.llm = judgement
            candidate.final = blend_with_llm(
                candidate.fused, judgement.score,
                SETTINGS.blend.signal_weight, SETTINGS.blend.llm_weight,
            )
            continue
        exemplars = LEARNER.exemplars(candidate.text)
        judgement = scorer.score(
            candidate.text, candidate.start, candidate.end,
            candidate.features or WindowFeatures(), exemplars, profile,
        )
        candidate.llm = judgement
        candidate.final = blend_with_llm(
            candidate.fused, judgement.score,
            SETTINGS.blend.signal_weight, SETTINGS.blend.llm_weight,
        )
        judgements[candidate.id] = judgement.model_dump(mode="json")
        _write_checkpoint(
            checkpoint_path,
            {
                "version": 1,
                "signature": signature,
                "scored": [c.model_dump(mode="json") for c in scored],
                "warnings": warnings,
                "asr_backend": asr_backend,
                "language": detected_language,
                "duration_s": duration_value,
                "judgements": judgements,
            },
        )
        if index % 4 == 0:
            report("score", 0.91 + 0.05 * (index / max(1, len(shortlist))), f"{index}/{len(shortlist)} windows")
            # The scorer is reading these moments and judging them. Quoting one
            # now and then makes the pause legible: this is what is being weighed.
            if candidate.text.strip():
                note(f'weighing: "{snippet(candidate.text)}"')

    # ---- personal re-ranker -------------------------------------------
    personal_model = personal.active()
    if personal_model is not None and personal_model.weights:
        # Taste and performance share one cap. When both are live, taste gets
        # 0.35 and performance 0.20 (total 0.55); taste alone keeps 0.6.
        personal.apply_blend(
            shortlist,
            personal_model,
            LEARNER.model(),
            personal.BLEND_CAP,
            0.55 - personal.BLEND_CAP,
        )
    else:
        LEARNER.rerank(shortlist)

    # ---- selection -----------------------------------------------------
    report("select", 0.97, "picking non-overlapping clips")
    selected, dropped = select_clips(shortlist, SETTINGS.gates, limit=limit)
    selected = diversify_order(selected)
    note(f"kept {len(selected)}, dropped {len(dropped)} for overlap or quality")
    for rank, candidate in enumerate(selected, start=1):
        candidate.rank = rank

    # ---- grounding + scorecard ----------------------------------------
    for candidate in selected + dropped:
        hook = candidate.llm.hook if candidate.llm else ""
        ratio = grounding_ratio(hook, candidate.text) if hook else 0.0
        candidate.scorecard = build_scorecard(candidate, candidate.features or WindowFeatures(), ratio)
        if candidate.llm and not candidate.llm.understands_standalone:
            candidate.gates.append(
                GateResult(
                    id="llm_critique",
                    passed=False,
                    severity="warn",
                    detail="model judged it may not stand alone",
                )
            )

    rejected_non_shortlist = [c for c in scored if c.id not in shortlisted_ids]
    result = AnalysisResult(
        source=source,
        candidates=selected + dropped + rejected_non_shortlist,
        asr_backend=asr_backend,
        llm_backend=scorer.name,
        policy_version=policy.active().version,
        duration_s=duration_value,
        reel_quality=reel_quality(selected),
        language=normalise(detected_language or language),
        warnings=warnings,
    )
    # A fresh run re-derives words, so manual caption pages no longer line up
    # with them. Hook overrides are text the user wrote and survive.
    db.clear_clip_edits(source.id, kind="captions")
    db.save_analysis(result)
    try:
        checkpoint_path.unlink(missing_ok=True)
    except OSError:
        pass
    # Feed the measured run back into the estimator. Without this the pre-flight
    # figure is frozen at whatever the machine looked like the day it was
    # calibrated, which on a laptop that changes power plan is not a good memory.
    try:
        from . import estimate as _estimate

        _estimate.record_actual(source.id, time.perf_counter() - started_at)
    except Exception:  # noqa: BLE001
        # Calibration is a convenience; never fail an analysis over it.
        pass
    report("done", 1.0, f"{len(selected)} clips from {len(scored)} windows")
    return result


def peaks_for(source_id: str, level: int = 1024) -> tuple[np.ndarray, np.ndarray]:
    path = artifacts_for(source_id) / "peaks.npz"
    if not path.exists():
        raise FileNotFoundError("peaks not built yet")
    return load_peaks(path, level)


def trim_clip(
    source: SourceInfo,
    candidate_id: str,
    start: float | None = None,
    end: float | None = None,
    min_duration: float = 5.0,
) -> ClipCandidate:
    """Move a clip's in/out points and keep everything derived from them honest.

    Trimming is the one edit every clipper needs and almost none explain: change
    the timecode and the transcript, captions, gates and scorecard can all drift
    out of sync silently. Here the words are re-cut to the new span, the text is
    rebuilt from those words, and the gates are re-evaluated, so a trim that cuts
    a sentence in half *fails the structural gate* instead of shipping.
    """
    analysis = db.get_analysis(source.id)
    if analysis is None:
        raise FileNotFoundError("no analysis for this source")
    candidate = next((c for c in analysis.candidates if c.id == candidate_id), None)
    if candidate is None:
        raise KeyError("clip not found")

    upper = source.duration or candidate.end
    new_start = candidate.start if start is None else float(start)
    new_end = candidate.end if end is None else float(end)
    new_start = max(0.0, min(new_start, candidate.end - min_duration))
    new_end = max(new_start + min_duration, min(new_end, upper))
    moved = (
        abs(new_start - candidate.start) > 1e-6
        or abs(new_end - candidate.end) > 1e-6
    )

    words = [
        w.model_copy(
            update={
                "start": max(w.start, new_start),
                "end": min(w.end, new_end),
            }
        )
        for w in candidate.words
        if w.end > new_start + 1e-6 and w.start < new_end - 1e-6
    ]
    text = " ".join(w.text for w in words).strip()

    candidate.start = round(new_start, 3)
    candidate.end = round(new_end, 3)
    candidate.words = words
    candidate.text = text

    window = Window(
        start=candidate.start,
        end=candidate.end,
        text=text,
        word_probs=[w.prob for w in words],
        utterance_count=1 if words else 0,
        first_terminal=True,
        last_terminal=text.rstrip().endswith((".", "!", "?", "...")),
    )
    # Recompute the word-derived numbers from the trimmed transcript, but carry
    # over the measured speech coverage: re-deriving it here would report 100%
    # coverage for a stretch that was never checked, which is laundering.
    coverage = candidate.features.speech_coverage if candidate.features else 1.0
    features = window_features(
        text, candidate.start, candidate.end, [w.prob for w in words], None
    )
    features.speech_coverage = coverage
    candidate.features = features
    candidate.gates = [
        g for g in candidate.gates if g.id in {"not_shortlisted", "llm_critique"}
    ] + evaluate_gates(
        window, features, words, SETTINGS.gates, upper,
        script_for_language(analysis.language),
    )
    candidate.blocked = any(not g.passed and g.severity == "block" for g in candidate.gates)

    hook = candidate.llm.hook if candidate.llm else ""
    candidate.scorecard = build_scorecard(
        candidate, features, grounding_ratio(hook, text) if hook else 0.0
    )
    if moved:
        # Page timings were written against the old in/out points. Re-deriving
        # from the re-cut words is honest; carrying the edit over would drift.
        candidate.caption_pages = None
        db.clear_clip_edits(source.id, candidate_id, "captions")

    db.save_analysis(analysis)
    return candidate

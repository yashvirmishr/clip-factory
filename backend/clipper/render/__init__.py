"""Clip rendering: caption pages -> ASS -> a finished vertical MP4."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from ..config import SETTINGS
from ..domain import ClipCandidate, SourceInfo, stable_id
from ..pipeline.caption import pages_for
from .ass import resolve_style, style_summary, write_ass
from .ffmpeg import (
    FRAMINGS,
    QUALITIES,
    SIZES,
    RenderSpec,
    build_mux_args,
    build_video_args,
    choose_encoder,
    ffprobe_duration,
)

# Long clips are encoded as independent video-only segments, so a crash keeps
# every finished segment and the next run starts at the first unfinished one.
SEGMENT_SECONDS = 15.0
_RESUME_VERSION = 1


class RenderError(RuntimeError):
    pass


def _playable(path: Path, expected: float | None = None, min_bytes: int = 10_000) -> bool:
    """True only for a file ffprobe can read as a real video of sane length."""
    try:
        if not path.is_file() or path.stat().st_size < min_bytes:
            return False
    except OSError:
        return False
    duration = ffprobe_duration(path)
    if duration <= 0.05:
        return False
    if expected is not None:
        tolerance = max(1.5, expected * 0.25)
        if abs(duration - expected) > tolerance:
            return False
    return True


def _run_ffmpeg(args: list[str], cwd: Path):
    return subprocess.run(
        args, cwd=str(cwd), capture_output=True, text=True, timeout=3600
    )


def _write_json(path: Path, payload: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(json.dumps(payload), "utf-8")
        os.replace(temp, path)
    except OSError:
        pass


def _plan_payload(plan) -> dict | None:
    if plan is None:
        return None
    return {
        "src_w": plan.src_w,
        "src_h": plan.src_h,
        "crop_w": plan.crop_w,
        "knots": [[float(t), float(x)] for t, x in plan.knots],
        "confidence": float(plan.confidence),
        "method": plan.method,
    }


def _plan_from_payload(data: dict):
    from ..pipeline.framing import CropPlan

    return CropPlan(
        src_w=int(data["src_w"]),
        src_h=int(data["src_h"]),
        crop_w=int(data["crop_w"]),
        knots=tuple((float(k[0]), float(k[1])) for k in data.get("knots") or []),
        confidence=float(data.get("confidence", 0.0)),
        method=str(data.get("method") or "activity"),
    )


def _plan_cache_path(work: Path, candidate: ClipCandidate) -> Path:
    key = stable_id(candidate.id, f"{candidate.start:.2f}", f"{candidate.end:.2f}")
    return work / f"plan-{key}.json"


def _load_plan_cache(path: Path) -> tuple[bool, object]:
    try:
        payload = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return False, None
    if payload.get("version") != _RESUME_VERSION:
        return False, None
    raw = payload.get("plan")
    if raw is None:
        return True, None
    try:
        return True, _plan_from_payload(raw)
    except (KeyError, TypeError, ValueError):
        return False, None


def _shifted_plan(plan, offset: float):
    """Clip-relative crop plan shifted to the start of one segment."""
    from ..pipeline.framing import CropPlan

    if offset <= 0 or plan is None or not plan.knots:
        return plan
    max_x = float(plan.maximum_x)
    x0 = min(max_x, max(0.0, plan.at(offset)))
    knots: list[tuple[float, float]] = [(0.0, x0)]
    for t, x in plan.knots:
        if t > offset + 1e-6:
            knots.append((max(0.0, t - offset), min(max_x, max(0.0, float(x)))))
    return CropPlan(
        src_w=plan.src_w,
        src_h=plan.src_h,
        crop_w=plan.crop_w,
        knots=tuple(knots),
        confidence=plan.confidence,
        method=plan.method,
    )


def _segments_for(duration: float) -> list[tuple[int, float, float]]:
    """Split a clip into (index, clip-relative offset, seconds) pieces."""
    duration = max(0.05, float(duration))
    segments: list[tuple[int, float, float]] = []
    offset = 0.0
    while offset < duration - 1e-6:
        seg_dur = min(SEGMENT_SECONDS, duration - offset)
        if seg_dur < 0.05 and segments:
            index, prev_offset, prev_dur = segments[-1]
            segments[-1] = (index, prev_offset, prev_dur + seg_dur)
            break
        segments.append((len(segments), offset, max(0.05, seg_dur)))
        offset += seg_dur
    return segments or [(0, 0.0, duration)]


def _read_encoder(resume_dir: Path) -> str:
    try:
        payload = json.loads((resume_dir / "state.json").read_text("utf-8"))
    except (OSError, ValueError):
        return ""
    if payload.get("version") != _RESUME_VERSION:
        return ""
    return str(payload.get("encoder") or "")


def _write_encoder(resume_dir: Path, encoder: str) -> None:
    _write_json(resume_dir / "state.json", {"version": _RESUME_VERSION, "encoder": encoder})


def renders_dir() -> Path:
    path = (SETTINGS.data_dir / "renders").resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def latest_saved_render(candidate: ClipCandidate) -> dict | None:
    """The newest finished MP4 on disk for one clip, if any."""
    files = [
        path
        for path in renders_dir().glob(f"{candidate.id}-*.mp4")
        if _playable(path)
    ]
    if not files:
        return None
    latest = max(files, key=lambda path: (path.stat().st_mtime, path.name))
    # Name: <clip id>-<style key>-<framing>-<quality>-<digest>.mp4. The style key
    # may contain dashes, so framing and quality are read from the right.
    parts = latest.stem.split("-")
    framing, quality = "blur", "standard"
    if len(parts) >= 5:
        framing, quality = parts[-3], parts[-2]
    width, height = SIZES.get(quality, SIZES["standard"])
    return {
        "cached": True,
        "url": f"/api/renders/{latest.name}",
        "filename": latest.name,
        "path": str(latest.resolve()),
        "duration": round(candidate.duration, 2),
        "bytes": latest.stat().st_size,
        "quality": quality,
        "framing": framing,
        "width": width,
        "height": height,
    }


def render_clip(
    source: SourceInfo,
    candidate: ClipCandidate,
    preset_key: str = "hormozi",
    framing: str = "blur",
    force: bool = False,
    progress=None,
    quality: str = "standard",
) -> dict:
    from ..pipeline.framing import plan_for_clip
    from ..pipeline.scenes import cuts_for

    if framing not in FRAMINGS:
        framing = "blur"
    if quality not in QUALITIES:
        quality = "standard"
    width, height = SIZES[quality]
    # A clip's saved preset and overrides win over the caller's default, so two
    # clips in one reel can look different and the studio preview, the burn and
    # the ASS download cannot disagree about the same clip.
    style = resolve_style(candidate.caption_style, preset_key)
    work = renders_dir() / candidate.id

    # Resolve "auto" before naming the file: a failed sampling pass falls back to
    # a centred crop, and the filename must not claim otherwise. Cache the plan
    # so a resumed render does not rescan the source for scene activity.
    plan = None
    if framing == "auto":
        cache_path = _plan_cache_path(work, candidate)
        found, cached_plan = _load_plan_cache(cache_path)
        if found:
            plan = cached_plan
        else:
            if progress:
                progress("framing", 0.12, "finding the subject")
            plan = plan_for_clip(source, candidate, cuts_for(source.path, None, source.duration))
            _write_json(
                cache_path,
                {"version": _RESUME_VERSION, "plan": _plan_payload(plan)},
            )
        if plan is None:
            framing = "crop"

    pages = pages_for(candidate, SETTINGS.captions)
    if not pages:
        raise RenderError("this clip has no caption pages to burn")

    # Captions are part of the picture, so they are part of the cache key. A
    # manual edit must never come back as a cached render of the old words.
    # The style is part of the picture too: restyling must not return the old
    # pixels from cache.
    digest = stable_id(
        *(page.model_dump_json() for page in pages),
        f"{style.key}:{style.font}:{style.size}:{style.primary}:{style.secondary}"
        f":{style.outline_width}:{style.margin_v}:{style.uppercase}:{style.karaoke}",
        quality,
        f"{width}x{height}",
    )
    out = renders_dir() / f"{candidate.id}-{style.key}-{framing}-{quality}-{digest}.mp4"

    if out.exists() and not force:
        if _playable(out):
            return {
                "cached": True,
                "url": f"/api/renders/{out.name}",
                "filename": out.name,
                # The local path is what publishing uploads; the browser never needs
                # it for playback, but it is the only identifier the POST accepts.
                "path": str(out.resolve()),
                "duration": round(ffprobe_duration(out), 2),
                "style": style_summary(style),
                "framing": framing,
                "quality": quality,
                "width": width,
                "height": height,
                "crop": plan.summary() if plan else None,
            }
        # A truncated or corrupt file from an earlier crash is not a cache hit.
        try:
            out.unlink(missing_ok=True)
        except OSError:
            pass

    if progress:
        progress("captions", 0.18, f"{len(pages)} pages")

    work.mkdir(parents=True, exist_ok=True)
    resume_dir = work / f".resume-{stable_id(out.name)[:12]}"
    resume_dir.mkdir(parents=True, exist_ok=True)
    encoder = _read_encoder(resume_dir)
    if encoder not in ("h264_nvenc", "h264_amf", "libx264"):
        if progress:
            progress("render", 0.22, "selecting encoder")
        encoder = choose_encoder()
        _write_encoder(resume_dir, encoder)

    duration = max(0.05, candidate.end - candidate.start)
    filter_threads = max(1, min(8, (os.cpu_count() or 4) - 2))
    segments = _segments_for(duration)
    total = len(segments)
    done = 0
    for index, offset, seg_dur in segments:
        seg_path = resume_dir / f"seg-{index:03d}.mp4"
        part = resume_dir / f"seg-{index:03d}.part.mp4"
        part.unlink(missing_ok=True)
        if _playable(seg_path, expected=seg_dur):
            done += 1
            if progress:
                progress(
                    "render", 0.35 + 0.53 * (done / total),
                    f"resumed segment {done}/{total}",
                )
            continue
        seg_path.unlink(missing_ok=True)
        ass_path = write_ass(
            pages,
            style,
            candidate.start + offset,
            resume_dir / f"seg-{index:03d}.ass",
            SETTINGS.captions.max_chars_per_line,
            SETTINGS.captions.max_lines,
        )
        seg_plan = _shifted_plan(plan, offset) if plan else None
        attempts = [encoder] if encoder == "libx264" else [encoder, "libx264"]
        failure = ""
        encoded = False
        for enc in attempts:
            if progress:
                detail = f"segment {index + 1}/{total} · {enc} · {framing} · {quality}"
                if seg_plan and index == 0:
                    detail += f" · {len(seg_plan.knots)} knot crop"
                progress("render", 0.35 + 0.53 * (index / total), detail)
            spec = RenderSpec(
                src=Path(source.path).resolve(),
                out=part.resolve(),
                start=candidate.start + offset,
                duration=seg_dur,
                ass_name=ass_path.name,
                framing=framing,
                width=width,
                height=height,
                quality=quality,
                encoder=enc,
                filter_threads=filter_threads,
                crop_w=seg_plan.crop_w if seg_plan else 0,
                crop_expr=seg_plan.expression() if seg_plan else "",
            )
            result = _run_ffmpeg(build_video_args(spec), resume_dir)
            if result.returncode == 0 and _playable(part, expected=seg_dur, min_bytes=1024):
                os.replace(part, seg_path)
                if enc != encoder:
                    # A driver can disappear between the probe and the real run;
                    # a hardware encoder is never worth failing a render over.
                    encoder = enc
                    _write_encoder(resume_dir, encoder)
                encoded = True
                break
            failure = result.stderr.strip()[:600] or "ffmpeg produced an incomplete segment"
            part.unlink(missing_ok=True)
        if not encoded:
            raise RenderError(f"ffmpeg failed: {failure}")
        done += 1
        if progress:
            progress(
                "render",
                0.35 + 0.53 * (done / total),
                f"saved segment {done}/{total}",
            )

    list_path = resume_dir / "list.txt"
    list_path.write_text(
        "\n".join(f"file 'seg-{index:03d}.mp4'" for index, _, _ in segments) + "\n",
        "utf-8",
    )
    if progress:
        progress("render", 0.9, "muxing")
    temp_out = out.with_name(out.name + ".partial")
    temp_out.unlink(missing_ok=True)
    mux_spec = RenderSpec(
        src=Path(source.path).resolve(),
        out=temp_out.resolve(),
        start=candidate.start,
        duration=duration,
        ass_name="",
        framing=framing,
        width=width,
        height=height,
        quality=quality,
        encoder=encoder,
    )
    result = _run_ffmpeg(build_mux_args(mux_spec, list_path.name), resume_dir)
    if result.returncode != 0:
        temp_out.unlink(missing_ok=True)
        raise RenderError(f"ffmpeg mux failed: {result.stderr.strip()[:600]}")
    if not _playable(temp_out, expected=duration):
        temp_out.unlink(missing_ok=True)
        raise RenderError("ffmpeg produced an incomplete final render")
    os.replace(temp_out, out)
    shutil.rmtree(resume_dir, ignore_errors=True)

    duration_out = ffprobe_duration(out)
    return {
        "cached": False,
        "url": f"/api/renders/{out.name}",
        "filename": out.name,
        "path": str(out.resolve()),
        "duration": round(duration_out, 2),
        "bytes": out.stat().st_size,
        "pages": len(pages),
        "style": style_summary(style),
        "framing": framing,
        "quality": quality,
        "width": width,
        "height": height,
        "encoder": encoder,
        "crop": plan.summary() if plan else None,
    }

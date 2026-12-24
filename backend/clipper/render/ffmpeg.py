"""ffmpeg argument construction for vertical clip renders.

Arguments are built as pure data (a list) so the graph can be asserted in tests
without spawning a process. The ASS file is referenced by basename and ffmpeg is
run with ``cwd`` set to its directory - that sidesteps the Windows colon and
backslash escaping rules inside filter strings, which are a reliable source of
silently dropped captions.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"

FRAMINGS = ("auto", "blur", "crop")

# Draft is for checking timing and captions; it renders at 720x1280 and skips
# loudness normalisation. Standard is the delivery default. High spends more
# clock on the encoder for the cleanest master.
QUALITIES = ("draft", "standard", "high")
SIZES = {"draft": (720, 1280), "standard": (1080, 1920), "high": (1080, 1920)}


@dataclass
class RenderSpec:
    src: Path
    out: Path
    start: float
    duration: float
    ass_name: str
    framing: str = "blur"
    width: int = 1080
    height: int = 1920
    encoder: str = ""
    crf: int = 21
    preset: str = "veryfast"
    quality: str = "standard"
    threads: int = 0
    filter_threads: int = 0
    blur_sigma: int = 24
    loudness_lufs: float = -14.0
    # "auto" framing only: source-pixel width of the 9:16 column and the
    # time-varying x expression produced by pipeline.framing.
    crop_w: int = 0
    crop_expr: str = ""

    @property
    def duration_s(self) -> float:
        return max(0.05, self.duration)


@lru_cache(maxsize=1)
def available_encoders() -> frozenset[str]:
    try:
        output = subprocess.run(
            [FFMPEG, "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=30,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        return frozenset()
    return frozenset(token for token in ("h264_nvenc", "h264_amf", "libx264") if token in output)


def choose_encoder() -> str:
    """First encoder that actually works, not just one that exists.

    ffmpeg ships h264_nvenc compiled in even on machines with no NVIDIA driver,
    where it fails at open time with 'Cannot load nvcuda.dll'. Availability is
    therefore verified by encoding one frame.
    """
    working = working_encoders()
    return working[0] if working else "libx264"


@lru_cache(maxsize=1)
def working_encoders() -> tuple[str, ...]:
    available = available_encoders()
    usable: list[str] = []
    for name in ("h264_nvenc", "h264_amf"):
        if name not in available:
            continue
        probe = [
            FFMPEG, "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
            "-frames:v", "1", "-c:v", name, "-f", "null", "-",
        ]
        try:
            result = subprocess.run(probe, capture_output=True, timeout=25)
        except (subprocess.SubprocessError, OSError):
            continue
        if result.returncode == 0:
            usable.append(name)
    if "libx264" in available:
        usable.append("libx264")
    return tuple(usable)


def build_filter_graph(spec: RenderSpec) -> str:
    w, h = spec.width, spec.height
    ass = f"ass={spec.ass_name}"
    if spec.framing == "auto" and spec.crop_w > 0:
        # Follow the subject: crop a 9:16 column out of the source, moving x per
        # frame, then scale to the delivery size. Quotes keep ffmpeg's filter
        # parser from reading the commas inside the if() chain as separators.
        x = spec.crop_expr or "0"
        return (
            f"[0:v]crop={spec.crop_w}:ih:x='{x}':y=0,"
            f"scale={w}:{h}:flags=bicubic,{ass}[v]"
        )
    if spec.framing in ("auto", "crop"):
        # No plan (the media could not be sampled): a still centre crop. "auto"
        # promised a crop, so falling through to the blur pad would silently
        # deliver a different look than the one that was asked for.
        #
        # Crop before scaling. The old scale-to-fill-then-crop chain scaled the
        # whole 16:9 frame up to 3413x1920 only to throw ~70% of those pixels
        # away; cropping first touches the 607x1080 column once. Same picture,
        # a third less clock on the common landscape source.
        return (
            f"[0:v]crop=w='min(iw,ih*9/16)':h='min(ih,iw*16/9)':"
            f"x='(iw-ow)/2':y='(ih-oh)/2',"
            f"scale={w}:{h}:flags=bicubic,{ass}[v]"
        )
    # Blur a quarter-size copy and scale it back up: the result is visually the
    # same at this radius, and the gaussian runs on 1/16th of the pixels. Scale
    # straight down instead of doing the full-size scale/crop first: the old
    # order moved 16x more pixels through the scaler for the same soft fill.
    bw = max(2, int(round(w / 8)) * 2)
    bh = max(2, int(round(h / 8)) * 2)
    sigma = max(0.5, spec.blur_sigma * bw / w)
    return (
        f"[0:v]split=2[bg][fg];"
        f"[bg]scale={bw}:{bh}:force_original_aspect_ratio=increase,"
        f"crop={bw}:{bh},gblur=sigma={sigma:g},"
        f"scale={w}:{h}:flags=bilinear[bgb];"
        f"[fg]scale={w}:-2:force_original_aspect_ratio=decrease:flags=bicubic[fgs];"
        f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,{ass}[v]"
    )


def encoder_args(spec: RenderSpec) -> list[str]:
    encoder = spec.encoder or "libx264"
    quality = spec.quality if spec.quality in QUALITIES else "standard"
    if encoder == "h264_nvenc":
        # p1 is fastest, p6 slowest/cleanest; cq is the quality knob.
        preset = {"draft": "p1", "standard": "p4", "high": "p6"}[quality]
        cq = max(1, spec.crf + {"draft": 5, "standard": 2, "high": -1}[quality])
        return ["-c:v", "h264_nvenc", "-preset", preset, "-cq", str(cq), "-pix_fmt", "yuv420p"]
    if encoder == "h264_amf":
        # AMF's "speed" mode is not faster in practice on this pipeline - the
        # decoder and filters dominate - so it is only used for draft, where
        # denoise is off and the smaller frame is the real saving.
        amf_quality = {"draft": "speed", "standard": "balanced", "high": "quality"}[quality]
        qp = max(1, spec.crf + {"draft": 3, "standard": 1, "high": -1}[quality])
        return ["-c:v", "h264_amf", "-quality", amf_quality, "-rc", "cqp",
                "-qp_i", str(qp), "-qp_p", str(qp), "-pix_fmt", "yuv420p"]
    preset = spec.preset
    crf = spec.crf
    if quality == "draft":
        preset, crf = "ultrafast", spec.crf + 3
    elif quality == "high":
        preset, crf = "medium", max(1, spec.crf - 2)
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p"]


def build_args(spec: RenderSpec) -> list[str]:
    args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    if spec.start > 0:
        args += ["-ss", f"{spec.start:.3f}"]
    args += ["-i", str(spec.src), "-t", f"{spec.duration_s:.3f}"]
    args += ["-filter_complex", build_filter_graph(spec), "-map", "[v]", "-map", "0:a:0?"]
    if spec.filter_threads > 0:
        args += ["-filter_complex_threads", str(spec.filter_threads)]
    args += encoder_args(spec)
    if spec.threads > 0:
        args += ["-threads", str(spec.threads)]
    if spec.quality != "draft":
        # Draft skips single-pass loudnorm: it is a preview, and normalisation
        # can only be judged on the final master anyway.
        args += ["-af", f"loudnorm=I={spec.loudness_lufs}:TP=-1.5:LRA=11"]
    args += [
        "-c:a", "aac",
        "-b:a", "160k" if spec.quality == "draft" else "192k",
        "-ar", "48000",
    ]
    if spec.quality != "draft":
        # Relocating the moov atom is a second pass over the file; a draft can
        # be watched where it lands.
        args += ["-movflags", "+faststart"]
    args += ["-map_metadata", "-1", str(spec.out)]
    return args


def build_video_args(spec: RenderSpec) -> list[str]:
    """Video-only encode used for one resumable render segment."""
    args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    if spec.start > 0:
        args += ["-ss", f"{spec.start:.3f}"]
    args += ["-i", str(spec.src), "-t", f"{spec.duration_s:.3f}"]
    args += ["-filter_complex", build_filter_graph(spec), "-map", "[v]"]
    if spec.filter_threads > 0:
        args += ["-filter_complex_threads", str(spec.filter_threads)]
    args += encoder_args(spec)
    if spec.threads > 0:
        args += ["-threads", str(spec.threads)]
    args += ["-an", "-map_metadata", "-1", str(spec.out)]
    return args


def build_mux_args(spec: RenderSpec, concat_list: str) -> list[str]:
    """Join finished video-only segments and mux the normalised source audio."""
    args = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "concat", "-safe", "0", "-i", concat_list,
    ]
    if spec.start > 0:
        args += ["-ss", f"{spec.start:.3f}"]
    args += ["-i", str(spec.src)]
    args += ["-map", "0:v:0", "-map", "1:a:0?", "-c:v", "copy"]
    if spec.quality != "draft":
        args += ["-af", f"loudnorm=I={spec.loudness_lufs}:TP=-1.5:LRA=11"]
    args += [
        "-c:a", "aac",
        "-b:a", "160k" if spec.quality == "draft" else "192k",
        "-ar", "48000",
        "-t", f"{spec.duration_s:.3f}",
    ]
    if spec.quality != "draft":
        args += ["-movflags", "+faststart"]
    args += ["-map_metadata", "-1", "-f", "mp4", str(spec.out)]
    return args


def ffprobe_duration(path: Path) -> float:
    try:
        output = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=60,
        ).stdout.strip()
        return float(output)
    except (subprocess.SubprocessError, OSError, ValueError):
        return 0.0

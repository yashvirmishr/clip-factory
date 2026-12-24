"""Central configuration: paths, scoring weights, gate thresholds.

Everything tunable lives here so the pipeline modules stay pure and testable.
Values are overridable via ``CLIPPER_*`` environment variables or a
``config.json`` in the app data directory.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path


def app_data_dir() -> Path:
    base = os.environ.get("CLIPPER_DATA_DIR")
    if base:
        return Path(base)
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", Path.home()))
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return root / "ClipFactory"


def tools_dir() -> Path:
    """Where downloaded executables live: ``<data>/bin`` by default.

    ``CLIPPER_TOOLS_DIR`` exists for tests and for a portable install. It is
    read fresh each call so a temporary data directory takes effect.
    """
    override = (os.environ.get("CLIPPER_TOOLS_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    # SETTINGS does not exist yet while this module is still loading the
    # config; fall back to the same default it will get.
    settings = globals().get("SETTINGS")
    return Path(settings.data_dir if settings else app_data_dir()) / "bin"


def ensure_tools_on_path() -> None:
    """Put ``tools_dir()`` first on PATH.

    The pipeline resolves ``ffmpeg`` through PATH at call time, and whisper
    through ``find_whisper_cli``. Keeping the two in one folder that is
    already first means installing a program needs no restart and no
    environment variable the user has to remember.
    """
    entry = str(tools_dir())
    parts = [part for part in os.environ.get("PATH", "").split(os.pathsep) if part]
    if entry not in parts:
        os.environ["PATH"] = os.pathsep.join([entry, *parts])


@dataclass
class AudioConfig:
    sample_rate: int = 16_000
    frame_ms: int = 100
    fft_size: int = 2048
    # Excitement proxy: bursts of spectral flux with high zero-crossing rate.
    # Deliberately *not* called "laughter" - no model is involved.
    excitement_window_s: float = 2.0


@dataclass
class WindowConfig:
    target_s: float = 30.0
    min_s: float = 15.0
    max_s: float = 90.0
    stride_s: float = 5.0
    keep_multiplier: int = 3
    min_words: int = 25


@dataclass
class SignalWeights:
    """Fusion weights. Sum to 1.0 before the LLM blend."""

    audio: float = 0.28
    excitement: float = 0.14
    chat: float = 0.18
    speech: float = 0.24
    hook_lexicon: float = 0.16

    def normalised(self) -> dict[str, float]:
        total = self.audio + self.excitement + self.chat + self.speech + self.hook_lexicon
        if total <= 0:
            return {"audio": 0.2, "excitement": 0.2, "chat": 0.2, "speech": 0.2, "hook_lexicon": 0.2}
        return {
            "audio": self.audio / total,
            "excitement": self.excitement / total,
            "chat": self.chat / total,
            "speech": self.speech / total,
            "hook_lexicon": self.hook_lexicon / total,
        }


@dataclass
class BlendConfig:
    """How the deterministic fusion score combines with the LLM score."""

    signal_weight: float = 0.45
    llm_weight: float = 0.55
    # When the LLM is unavailable (stub scorer) the signal score carries fully.
    skip_llm_when_confident: float = 0.0


@dataclass
class GateConfig:
    min_words: int = 22
    min_asr_confidence: float = 0.55
    max_low_conf_ratio: float = 0.30
    min_speech_coverage: float = 0.40
    duration_min_s: float = 12.0
    duration_max_s: float = 95.0
    max_overlap_ratio: float = 0.20
    dedupe_cosine: float = 0.92
    # A reel should not come from one hot streak: this many picks per segment
    # are chosen first, then the rest of the slots take the best overflow.
    segment_s: float = 300.0
    max_per_segment: int = 2
    hook_window_s: float = 3.0
    stream_warmup_s: float = 90.0
    # Deprecated: kept so an older config.json still loads. The hallucination
    # gate now measures script switching against the analysis language.
    max_non_latin_ratio: float = 0.15
    max_script_switch_ratio: float = 0.5
    sponsor_keywords: tuple[str, ...] = (
        "sponsor",
        "sponsored by",
        "promo code",
        "use my code",
        "today's sponsor",
        "todays sponsor",
        "thanks to our sponsor",
        "link in the description",
        "check out the link",
    )
    blocklist: tuple[str, ...] = ()


@dataclass
class CaptionConfig:
    """Caption page grouping. Chars are counted without spaces."""

    max_words: int = 4
    min_words: int = 1
    max_chars_per_line: int = 22
    max_lines: int = 2
    cps_limit: float = 19.0
    gap_split_s: float = 0.45
    min_page_s: float = 0.35
    # Used when a clip has not saved its own preset. A per-clip style wins, so
    # changing this never restyles a clip someone already shaped.
    default_preset: str = "hormozi"


@dataclass
class SceneConfig:
    """Scene-cut detection.

    Cuts are used to nudge window boundaries onto real edits and to give the
    reframer one framing decision per shot. Detection stays cheap, so its
    tolerance stays sub-second and it never decides *which* moments matter.
    """

    enabled: bool = True
    threshold: float = 0.32
    min_gap_s: float = 1.0
    snap_tolerance_s: float = 0.75
    chapter_seconds: float = 300.0
    # Sources longer than this skip the dense detection fallback: decoding two
    # hours of video for a cosmetic edge nudge is not a good trade on a laptop.
    dense_max_s: float = 2400.0


@dataclass
class FramingConfig:
    """Subject-aware vertical crop (the "auto" framing mode)."""

    sample_fps: float = 2.0
    grid_width: int = 96
    grid_height: int = 54
    motion_weight: float = 0.75
    skin_weight: float = 0.25
    min_shot_s: float = 0.4
    # Face-aware framing is opt-in: empty means the motion tracker, which needs
    # no optional dependency.
    face_model: str = ""
    detect_fps: float = 4.0
    detect_width: int = 320
    face_score: float = 0.6
    zoom: str = "none"  # none | auto
    ema_alpha: float = 0.3
    deadband_px: float = 8.0
    max_knots: int = 24


@dataclass
class LearnConfig:
    """Feedback loop tuning."""

    min_decisions_for_ranker: int = 40
    retrain_every: int = 10
    few_shot_k: int = 3  # approved + rejected pairs
    style_profile_every: int = 20
    l2: float = 0.01
    lr: float = 0.05
    epochs: int = 400
    holdout_ratio: float = 0.25


@dataclass
class HardwareConfig:
    reserve_threads: int = 2
    reserve_ram_gb: float = 1.5
    whisper_model: str = ""  # auto
    llm_model: str = ""  # auto


@dataclass
class Settings:
    audio: AudioConfig = field(default_factory=AudioConfig)
    windows: WindowConfig = field(default_factory=WindowConfig)
    weights: SignalWeights = field(default_factory=SignalWeights)
    blend: BlendConfig = field(default_factory=BlendConfig)
    gates: GateConfig = field(default_factory=GateConfig)
    scenes: SceneConfig = field(default_factory=SceneConfig)
    framing: FramingConfig = field(default_factory=FramingConfig)
    captions: CaptionConfig = field(default_factory=CaptionConfig)
    learn: LearnConfig = field(default_factory=LearnConfig)
    hardware: HardwareConfig = field(default_factory=HardwareConfig)
    data_dir: Path = field(default_factory=app_data_dir)
    # Whisper.cpp binary + model, resolved by the ASR backend at runtime.
    whisper_cli: str = ""
    whisper_model_path: str = ""
    vad_model_path: str = ""
    llm_model_path: str = ""
    llama_url: str = ""

    def media_dir(self) -> Path:
        return self.data_dir / "media"

    def artifacts_dir(self) -> Path:
        return self.data_dir / "artifacts"

    def db_path(self) -> Path:
        return self.data_dir / "clipper.sqlite3"

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.media_dir(), self.artifacts_dir()):
            p.mkdir(parents=True, exist_ok=True)

    def to_json(self) -> dict:
        d = asdict(self)
        d["data_dir"] = str(self.data_dir)
        return d


def _apply_overrides(settings: Settings, raw: dict) -> Settings:
    scalar_fields = {f.name for f in fields(Settings)}
    for key, value in raw.items():
        if key == "data_dir":
            if value:
                settings.data_dir = Path(value)
            continue
        if isinstance(value, dict):
            section = getattr(settings, key, None)
            if section is None or not is_dataclass(section):
                continue
            section_fields = {f.name for f in fields(section)}
            for k, v in value.items():
                if k in section_fields:
                    setattr(section, k, tuple(v) if isinstance(v, list) else v)
            continue
        # Scalar settings (whisper_model_path, llama_url, ...) used to be dropped
        # here, so anything the model manager activated vanished on next start.
        if key in scalar_fields:
            setattr(settings, key, value)
    return settings


def load_settings() -> Settings:
    settings = Settings()
    config_file = settings.data_dir / "config.json"
    if config_file.exists():
        try:
            _apply_overrides(settings, json.loads(config_file.read_text("utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    if os.environ.get("CLIPPER_LLAMA_URL"):
        settings.llama_url = os.environ["CLIPPER_LLAMA_URL"]
    if os.environ.get("CLIPPER_WHISPER_CLI"):
        settings.whisper_cli = os.environ["CLIPPER_WHISPER_CLI"]
    settings.ensure_dirs()
    # Absolute from here on: pipeline subprocesses run with their own cwd (the
    # renderer chdir's into the ASS directory), so a relative data dir resolves
    # against the wrong place and ffmpeg cannot open its output.
    settings.data_dir = settings.data_dir.resolve()
    return settings


SETTINGS = load_settings()
ensure_tools_on_path()

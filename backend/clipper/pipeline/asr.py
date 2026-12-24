"""Speech recognition backends.

Three interchangeable sources of word-level timings:

* ``WhisperCppASR``  - bundled ``whisper-cli`` (Vulkan / CUDA / CPU, VAD on).
* ``SubtitleASR``    - import an existing ``.srt`` / ``.vtt``; no model needed.
* ``StubASR``        - deterministic synthetic transcript, so the whole pipeline
                       and UI are exercisable before any model is downloaded.

All three return the same ``list[Utterance]``; nothing downstream knows which
one ran.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..domain import Utterance, Word, stable_id

_TS_RE = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{1,3})"
)
_VTT_INLINE_RE = re.compile(r"<(\d{2}):(\d{2}):(\d{2})\.(\d{3})>")
_TAG_RE = re.compile(r"\[_[A-Z0-9_]+\]|<[^>]+>|\{[^}]*\}")


class ASRError(RuntimeError):
    pass


@dataclass
class ASRResult:
    utterances: list[Utterance]
    backend: str
    language: str = "en"


def _ts_to_seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0


def parse_timestamp(text: str) -> float | None:
    match = _TS_RE.search(text)
    if not match:
        return None
    return _ts_to_seconds(match["h"], match["m"], match["s"], match["ms"])


def clean_text(text: str) -> str:
    text = _TAG_RE.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def split_words_proportional(start: float, end: float, text: str) -> list[Word]:
    """Even-ish split of a cue into words, weighted by length.

    Cue-level subtitles have no word timing; this is an estimate and is marked
    ``refined=False`` so the caption layer knows it may need snapping.
    """
    tokens = clean_text(text).split()
    if not tokens:
        return []
    weights = [len(t) + 1 for t in tokens]
    total = sum(weights)
    span = max(0.05, end - start)
    cursor = start
    words: list[Word] = []
    for token, weight in zip(tokens, weights, strict=False):
        dur = span * weight / total
        words.append(Word(text=token, start=cursor, end=cursor + dur, prob=0.9, refined=False))
        cursor += dur
    return words


def words_to_utterances(
    words: list[Word], max_gap: float = 1.0, max_s: float = 14.0, max_words: int = 42
) -> list[Utterance]:
    """Group words into sentence-ish units used for windows and captions."""
    if not words:
        return []
    words = sorted(words, key=lambda w: w.start)
    groups: list[list[Word]] = []
    current: list[Word] = []
    for word in words:
        if current:
            gap = word.start - current[-1].end
            span = word.end - current[0].start
            if gap > max_gap or span > max_s or len(current) >= max_words:
                groups.append(current)
                current = []
        current.append(word)
        if word.text.rstrip().endswith((".", "!", "?", "…")):
            groups.append(current)
            current = []
    if current:
        groups.append(current)

    utterances: list[Utterance] = []
    for group in groups:
        text = " ".join(w.text for w in group).strip()
        if not text:
            continue
        terminal = text.endswith((".", "!", "?", "…"))
        utterances.append(
            Utterance(
                start=group[0].start,
                end=group[-1].end,
                text=text,
                words=group,
                question=text.endswith("?"),
                terminal=terminal,
            )
        )
    return utterances


class SubtitleASR:
    """Import SRT or VTT. Uses inline VTT word timestamps when present."""

    name = "subtitle-import"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def available(self) -> bool:
        return self.path.exists()

    def _words_from_vtt_body(self, body: str) -> list[Word]:
        """Split a cue body on inline ``<hh:mm:ss.mmm>`` markers.

        Each marker starts the following run of text, so ``<t0>Nobody <t1>has``
        yields 'Nobody' from t0 to t1 and 'has' from t1 onwards.
        """
        marks = list(_VTT_INLINE_RE.finditer(body))
        if not marks:
            return []
        words: list[Word] = []
        for index, mark in enumerate(marks):
            start = _ts_to_seconds(mark.group(1), mark.group(2), mark.group(3), mark.group(4))
            next_mark = marks[index + 1] if index + 1 < len(marks) else None
            segment_end = next_mark.start() if next_mark else len(body)
            if next_mark:
                end = _ts_to_seconds(
                    next_mark.group(1), next_mark.group(2), next_mark.group(3), next_mark.group(4)
                )
            else:
                end = start + 0.3
            tokens = clean_text(body[mark.end():segment_end]).split()
            if not tokens:
                continue
            per = max(0.04, (max(start + 0.05, end) - start) / len(tokens))
            for offset, token in enumerate(tokens):
                word_start = start + offset * per
                words.append(
                    Word(text=token, start=round(word_start, 3), end=round(word_start + per, 3), refined=True)
                )
        return words

    def transcribe(self) -> ASRResult:
        raw = self.path.read_text("utf-8-sig", errors="replace")
        blocks = re.split(r"\r?\n\r?\n+", raw.strip())
        words: list[Word] = []
        for block in blocks:
            lines = [ln for ln in block.splitlines() if ln.strip()]
            if not lines:
                continue
            timing_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
            if timing_idx is None:
                continue
            left, _, right = lines[timing_idx].partition("-->") 
            start = parse_timestamp(left)
            end = parse_timestamp(right)
            if start is None or end is None:
                continue
            body = "\n".join(lines[timing_idx + 1 :])
            inline = self._words_from_vtt_body(body)
            if inline:
                words.extend(inline)
            else:
                words.extend(split_words_proportional(start, end, body))
        if not words:
            raise ASRError(f"No subtitle cues found in {self.path.name}")
        return ASRResult(words_to_utterances(words), self.name)


class WhisperCppASR:
    """Bundled whisper.cpp CLI. VAD on by default: it both speeds up streams and
    prevents the documented music/silence hallucination class."""

    name = "whisper.cpp"
    # A single two-hour whisper.cpp pass keeps the words but collapses
    # timestamps late in the file. Twelve-minute chunks keep the offsets honest
    # without cutting the eleven-minute fixture's last labelled beat.
    chunk_seconds: float = 720.0

    def __init__(
        self,
        cli: str,
        model_path: str,
        vad_model_path: str = "",
        language: str = "auto",
        threads: int = 0,
        translate: bool = False,
    ) -> None:
        self.cli = cli
        self.model_path = model_path
        self.vad_model_path = vad_model_path
        self.language = language
        self.threads = threads
        # whisper.cpp can only translate *into* English (-tr). It is not a
        # general translator, and the UI must not pretend otherwise.
        self.translate = translate

    @property
    def cache_key(self) -> str:
        """Cache namespace: changing the chunk size changes the transcript."""
        if self.chunk_seconds <= 0:
            return self.name
        return f"{self.name}-chunk{int(self.chunk_seconds)}"

    def available(self) -> bool:
        if not self.cli:
            return False
        resolved = shutil.which(self.cli) or (self.cli if Path(self.cli).exists() else "")
        if not resolved:
            return False
        return bool(self.model_path) and Path(self.model_path).exists()

    def build_command(self, wav: Path, out_prefix: Path) -> list[str]:
        cmd = [
            self.cli,
            "-m", self.model_path,
            "-f", str(wav),
            "-ml", "1",
            "-oj",
            "-of", str(out_prefix),
            "-np",
            "-fa",
        ]
        if self.vad_model_path and Path(self.vad_model_path).exists():
            cmd += [
                "--vad", "-vm", self.vad_model_path,
                "-vt", "0.5",
                "-vsd", "500",
                "-vp", "30",
            ]
        # whisper.cpp defaults to English, so "auto" has to be asked for by
        # name; omitting -l makes Detect automatically transcribe English.
        if self.language:
            cmd += ["-l", self.language]
        if self.translate:
            cmd += ["-tr"]
        if self.threads > 0:
            cmd += ["-t", str(self.threads)]
        return cmd

    def _run(self, wav: Path, out_prefix: Path) -> tuple[list[Word], str]:
        cmd = self.build_command(wav, out_prefix)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=24 * 3600)
        except FileNotFoundError as exc:
            raise ASRError(f"whisper-cli not found at {self.cli!r}") from exc
        if proc.returncode != 0:
            raise ASRError(f"whisper-cli failed: {proc.stderr.strip()[:500]}")
        json_path = Path(str(out_prefix) + ".json")
        if not json_path.exists():
            raise ASRError("whisper-cli produced no JSON output")
        # whisper.cpp can emit a raw token fragment that is not valid UTF-8
        # (usually at a chunk edge); replace it instead of failing the whole
        # transcription. The JSON structure around it stays intact.
        payload = json.loads(json_path.read_text("utf-8", errors="replace"))
        detected = str((payload.get("result") or {}).get("language") or "").strip()
        if not detected and self.language and self.language != "auto":
            detected = self.language

        words: list[Word] = []
        for seg in payload.get("transcription", []):
            text = clean_text(seg.get("text", ""))
            offsets = seg.get("offsets") or {}
            start = float(offsets.get("from", 0)) / 1000.0
            end = float(offsets.get("to", 0)) / 1000.0
            seg_words = split_words_proportional(start, end, text) if text else []
            for w in seg_words:
                w.refined = True
            words.extend(seg_words)
        return words, detected

    def _chunks(self, wav: Path, work_dir: Path) -> list[tuple[Path, float]]:
        """Split PCM WAV into equal parts, returning (path, start seconds)."""
        if self.chunk_seconds <= 0:
            return [(wav, 0.0)]
        with wave.open(str(wav), "rb") as source:
            rate = source.getframerate()
            width = source.getsampwidth()
            channels = source.getnchannels()
            total = source.getnframes()
            frames = max(1, int(self.chunk_seconds * rate))
            if total <= frames:
                return [(wav, 0.0)]
            parts: list[tuple[Path, float]] = []
            try:
                for index in range((total + frames - 1) // frames):
                    part = work_dir / f"asr-chunk-{index:03d}.wav"
                    with wave.open(str(part), "wb") as target:
                        target.setnchannels(channels)
                        target.setsampwidth(width)
                        target.setframerate(rate)
                        target.writeframes(source.readframes(frames))
                    parts.append((part, index * self.chunk_seconds))
            except Exception:
                for part, _ in parts:
                    part.unlink(missing_ok=True)
                raise
        return parts

    def _resume_prefix(self, wav: Path, resume_key: str) -> str:
        """Stable name for the per-chunk transcript checkpoints."""
        if resume_key:
            key = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in resume_key)
            return f"whisper-resume-{key[:80]}"
        try:
            size = wav.stat().st_size
        except OSError:
            size = 0
        key = stable_id(
            self.model_path, self.vad_model_path, self.language, self.translate,
            self.chunk_seconds, wav.name, size,
        )
        return f"whisper-resume-{key}"

    @staticmethod
    def _load_chunk_checkpoint(path: Path) -> tuple[list[Word], str] | None:
        try:
            payload = json.loads(path.read_text("utf-8"))
            if payload.get("version") != 1:
                return None
            words = [Word.model_validate(item) for item in payload.get("words") or []]
            return words, str(payload.get("language") or "")
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def transcribe(
        self,
        wav: str | Path,
        work_dir: str | Path,
        on_chunk: Callable[[int, int], None] | None = None,
        resume_key: str = "",
    ) -> ASRResult:
        wav = Path(wav)
        work_dir = Path(work_dir)
        resume_prefix = self._resume_prefix(wav, resume_key)
        # A killed build can leave chunk WAVs and half-written whisper JSON
        # behind; they are always disposable. Finished chunks live in their own
        # checkpoint files and are kept so a restart continues after the last
        # completed chunk instead of transcribing the whole file again.
        for stale in work_dir.glob("asr-chunk-*.wav"):
            stale.unlink(missing_ok=True)
        for stale in work_dir.glob("asr-[0-9][0-9][0-9].json"):
            stale.unlink(missing_ok=True)
        outputs: list[tuple[Path, Path]] = []
        generated: list[Path] = []
        words: list[Word] = []
        language = "en"
        completed = False
        try:
            try:
                parts = self._chunks(wav, work_dir)
            except (wave.Error, EOFError, OSError):
                # Not a plain PCM WAV (or unreadable header): keep the old
                # single-pass behaviour rather than refusing to transcribe.
                parts = [(wav, 0.0)]
            generated = [part for part, _ in parts if part != wav]
            for index, (part, offset) in enumerate(parts):
                checkpoint = work_dir / f"{resume_prefix}-{index:03d}.json"
                restored = self._load_chunk_checkpoint(checkpoint) if len(parts) > 1 else None
                if restored is not None:
                    part_words, detected = restored
                else:
                    # Keep the old single-pass artifact name for a short file;
                    # only real chunks get numbered temp JSON.
                    name = "asr" if len(parts) == 1 else f"asr-{index:03d}"
                    out_prefix = work_dir / name
                    outputs.append((part, Path(str(out_prefix) + ".json")))
                    raw_words, detected = self._run(part, out_prefix)
                    part_words = [
                        word.model_copy(
                            update={
                                "start": round(word.start + offset, 3),
                                "end": round(word.end + offset, 3),
                            }
                        )
                        for word in raw_words
                    ]
                    if len(parts) > 1:
                        # Atomic replace: a crash while writing this file must
                        # not leave a half JSON that looks like a finished chunk.
                        temp = checkpoint.with_name(checkpoint.name + ".tmp")
                        temp.write_text(
                            json.dumps(
                                {
                                    "version": 1,
                                    "language": detected,
                                    "words": [word.model_dump() for word in part_words],
                                },
                                ensure_ascii=False,
                            ),
                            "utf-8",
                        )
                        os.replace(temp, checkpoint)
                if index == 0:
                    language = detected or "en"
                words.extend(part_words)
                # Long videos are cut into chunks, and each chunk is minutes of
                # work. Reporting them is the difference between a bar that
                # moves and one that looks hung.
                if on_chunk is not None:
                    on_chunk(index + 1, len(parts))
            completed = True
        finally:
            # Chunk WAVs are a temporary duplicate of the source audio; the
            # transcript cache is the durable artifact. The original full WAV
            # is never in this list, so a single-pass run keeps its output.
            for part in generated:
                part.unlink(missing_ok=True)
            if generated:
                for _, json_path in outputs:
                    json_path.unlink(missing_ok=True)
            if completed:
                for checkpoint in work_dir.glob(f"{resume_prefix}-*.json"):
                    checkpoint.unlink(missing_ok=True)
        return ASRResult(words_to_utterances(words), self.name, language)


_STUB_LINES = [
    "Okay so nobody has actually tried this before, which is exactly why we should.",
    "I died in the first thirty seconds. There is no coming back from that.",
    "Wait, wait. Say that again but slowly, because that does not sound legal.",
    "This is the part where chat always tells me to stop and I never listen.",
    "The trick is you have to unplug it before it finishes the update.",
    "Everyone said it was impossible and honestly they were completely right.",
    "Here is the thing about money. It is not real and that is the whole problem.",
    "How do speedrunners find this in under four seconds?",
    "I have been doing this for six hours and the room still looks terrible.",
    "Can we talk about the fact that the last three runs were all faster?",
    "You will not believe what happened next. I still do not believe it.",
    "Three hundred people watched me fail that input live on stream.",
    "The developer actually replied to my post and called out the exact bug.",
    "Never trust an autosave that happens while the game is lagging.",
    "Best run of the night and of course the recording dropped a frame.",
    "So the plan is simple. We break it, we buy it, we pretend it was always broken.",
]


class StubASR:
    """Deterministic synthetic transcript for tests and for ``--demo`` mode."""

    name = "stub"

    def __init__(self, seed: int = 7) -> None:
        self.seed = seed

    def available(self) -> bool:
        return True

    def transcribe(
        self, duration: float = 600.0, mask: object | None = None
    ) -> ASRResult:
        words: list[Word] = []
        cursor = 4.0
        i = 0
        while cursor < duration - 6.0:
            line = _STUB_LINES[(i * 5 + self.seed) % len(_STUB_LINES)]
            tokens = line.split()
            per = 0.34
            for token in tokens:
                words.append(
                    Word(text=token, start=cursor, end=cursor + per, prob=0.94, refined=False)
                )
                cursor += per + 0.02
            cursor += 1.4
            i += 1
        return ASRResult(words_to_utterances(words), self.name)


def resolve_backend(
    *,
    whisper_cli: str = "",
    whisper_model: str = "",
    vad_model: str = "",
    subtitle_path: str | Path | None = None,
    threads: int = 0,
    language: str = "auto",
    translate: bool = False,
) -> object:
    """Prefer real ASR, fall back to subtitle import, never crash."""
    whisper = WhisperCppASR(
        whisper_cli, whisper_model, vad_model, language, threads, translate
    )
    if whisper.available():
        return whisper
    if subtitle_path and Path(subtitle_path).exists():
        return SubtitleASR(subtitle_path)
    return StubASR()

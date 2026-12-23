# Performance baseline

Measured, not estimated. This file records one run so a later change can be
compared against it; it is not a promise about other hardware. Re-run the two
commands below on the machine you care about.

## Machine

| Part | Value |
|---|---|
| CPU | AMD Ryzen 7 8840HS, 8 cores / 16 threads |
| GPU | AMD Radeon 780M (integrated) |
| OS | Windows |
| Python | 3.14.3 |
| ffmpeg | 9.0.1-full_build (gyan.dev) |

## Analysis

```powershell
$env:PYTHONPATH = "backend"
./.venv/Scripts/python.exe scripts/perf.py --stub
```

The generated demo is 180 s of synthetic video with tone audio, so `--stub` is
the comparable path: real ASR correctly transcribes nothing from tones and the
pipeline stops before scoring.

| Stage | Seconds | Peak MB | Budget MB |
|---|---|---|---|
| baseline (imported, idle) | - | 53 | - |
| audio | 0.15 | 82 | 900 |
| transcribe (stub) | 0.01 | 58 | 1400 |
| align | 0.02 | 56 | 1100 |
| windows | 0.56 | 57 | 1000 |
| signals | 0.11 | 57 | 1100 |
| gates | 0.12 | 58 | 1100 |
| score (heuristic stub) | 0.07 | 58 | 1200 |
| select | 0.08 | 60 | 1100 |
| done | 0.01 | 58 | 1200 |
| **total** | **1.12** | **82** | - |

Result: 66 windows scored, 6 clips selected, 100% reel quality on the shipped
fixture. The `windows` stage is the largest single cost because it includes the
keyframe scene pass and sentence-aligned window construction.

## Real VOD excerpt

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe scripts/perf.py data/media/real-vod-11m.mp4
```

Source: eleven minutes (`01:44:00`-`01:55:00`) of a real 720p Twitch Fortnite
VOD (the same excerpt as [the real-VOD gold fixture](../benchmarks/real/README.md)),
660.1 s, with real whisper.cpp ASR (`ggml-base.en.bin`, VAD on) instead of the
stub:

| Stage | Seconds | Peak MB | Budget MB |
|---|---|---|---|
| baseline (imported, idle) | - | 55 | - |
| audio | 0.63 | 92 | 900 |
| transcribe (whisper.cpp) | 16.53 | 59 | 1400 |
| align | 0.04 | 59 | 1100 |
| windows | 20.64 | 60 | 1000 |
| signals | 0.09 | 60 | 1100 |
| gates | 0.09 | 62 | 1100 |
| score (heuristic stub) | 0.08 | 62 | 1200 |
| select | 0.13 | 64 | 1100 |
| done | 0.02 | 63 | 1200 |
| **total** | **38.24** | **92** | - |

Result: 142 windows scored, 4 clips selected, 100% reel quality. The 16.53 s
transcribe figure is a real model pass over eleven minutes, not the stub's no-op.
The cold scene pass makes `windows` (20.64 s) the largest stage here; the demo
source is much shorter, so that stage is not comparable.

`perf.py` samples the Python parent only; whisper.cpp runs as a child process.
A separate sample of that child during the same excerpt peaked at **459 MB**, so
the effective ASR-stage peak is about 459 MB, still inside the 1400 MB budget.
The parent's 92 MB is not the whole pipeline's footprint.

This excerpt is not a substitute for a full stream, where silence, music and
scene changes are less uniform. The full run below measures that separately and
also exposes selection and residual timestamp problems the eleven-minute cut
does not.

## Full two-hour VOD

Source: the same public Twitch VOD, all 7198.7 s at 720p, real whisper.cpp
`ggml-base.en.bin` with VAD, heuristic scorer. This is a cold run: the audio
WAV, peak cache and transcript cache were deleted first.

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe scripts/perf.py data/media/v2938356893-full-fixed.mp4
```

The local file was assembled from six 20-minute HLS sections. Video is
stream-copied; audio is re-encoded to AAC 192 kbit/s with `aresample=async=1`.
A first pass that stream-copied both streams produced non-monotonic DTS at the
joins and a transcript that was not usable, so that file is not the benchmark.

| Stage | Seconds | Peak MB | Budget MB |
|---|---|---|---|
| baseline (imported, idle) | - | 54 | - |
| audio | 19.62 | 709 | 900 |
| transcribe (whisper.cpp) | 185.93 | 83 | 1400 |
| align | 0.28 | 73 | 1100 |
| windows | 80.15 | 78 | 1000 |
| signals | 0.75 | 82 | 1100 |
| gates | 0.47 | 92 | 1100 |
| score (heuristic stub) | 0.38 | 93 | 1200 |
| select | 0.23 | 114 | 1100 |
| done | 0.01 | 92 | 1200 |
| **total** | **287.82** | **709** | - |

Result: 871 windows scored, 8 clips selected, 100% structural reel quality.
The separate whisper.cpp child peaked at **522 MB**, roughly half the 1009.6 MB
single-pass peak. The price is time: ten 12-minute chunks reload the model nine
extra times, so transcribe rises from 167.9 s to 185.9 s. The parent's 709 MB
peak is the audio stage, not ASR. The whole job is 4.0% of source duration; a
warm repeat with audio and transcript already cached is 271.4 s, so use the cold
number when comparing machines.

The whisper pass is chunked in `WhisperCppASR` (`chunk_seconds = 720`), and
every word is shifted by its chunk's start. The transcript cache key includes
the chunk size, so the old unchunked cache file is not reused.

**This is a capacity result, not a pick-quality result.** None of the four
labelled excerpt beats is selected. Chunking fixed most of the old drift: the
single-digit-FPS phrase lands at 6378.4 s (label 6373.9), `left me no choice`
at 6445.8 s (label 6460.0), and `last 24 people` at 6619.4 s (label 6633.5).
The fourth phrase, `I can actually win`, is still 156 s late at 6977.1 s.
But alignment is only part of the miss: six of the eight picks sit between
1325.8 s and 1719.4 s, in a talk-heavy opening (podcast and orchestra), one is
at 4289.0 s and one at 6119.2 s. On this stream the picker chose continuous,
clean speech over the labelled gameplay. The internal 100% scorecard only says the eight
clips pass the structural gates; it is not evidence of the right moments. A
whole-stream label set and a segment-diversity cap are the next work. Until
then, treat the two-hour number as a capacity measurement, not a quality claim.

## Estimating a run before it starts

`backend/clipper/estimate.py` prices the job behind `/api/sources/{id}/estimate`.
The constants there come from running the real invocation (whisper.cpp `small`,
720 s chunks, Silero VAD, 12 threads) over three chunks of a 10009.7 s
Fortnite VOD on an idle 16-thread machine:

| Chunk start | Wall | Throughput | Segments |
|---|---|---|---|
| 1200 s | 24.4 s | 29.5x realtime | 585 |
| 4800 s | 22.6 s | 31.8x realtime | - |
| 8400 s | 111.1 s | 6.5x realtime | 1162 |

Two things this table settles. First, cost tracks **how much is said**, not
how long the file is: the slow chunk carries exactly twice the transcript
segments of the fast one. A single speed constant is wrong by ~5x somewhere on
every stream like this, which is why the UI shows a band and not a number.
Second, the same chunk took 204.7 s with the machine already busy and 24 s
idle, a factor of eight, so every published figure assumes an idle machine.

The estimate therefore reports `seconds` (density-weighted middle), `low`
(light speech) and `high` (dense speech). Each finished analysis is scored
against the prediction made for it in `record_actual`, and the median of the
last twelve ratios, clamped to 0.4-4.0, scales later estimates. The app learns
its own hardware instead of trusting this table forever.

Model load is 1.4 s per chunk measured on a 1 s WAV, so chunking costs about
20 s across this source and is not the reason anything is slow.
## Render

Measured through the running API on the longest ranked clip in the same fixture
(30.07 s), with `framing=auto`, `preset=hormozi` and `force=true`:

| Phase | Seconds |
|---|---|
| framing plan | 0.67 |
| caption pages | 0.004 |
| ffmpeg encode + mux | 5.15 |
| **job elapsed** | **5.83** |

Output: 1080x1920 H.264/AAC, 5.23 MB for 30.07 s (about 1.4 Mbps), 22 caption
pages. Encoder: `h264_amf` (the AMD hardware path passed its probe). The same
machine falls back to `libx264` at roughly half that speed when the hardware
path is unavailable.

## Frontend

`npm run build`, current tree:

| Artifact | Raw | Gzip |
|---|---|---|
| shell JS | 400.99 kB | 120.77 kB |
| CSS | 170.42 kB | 28.60 kB |
| lazy editor panels | 28.3 kB total | 10.6 kB total |

The four inspector tab panels (`CoachPanel`, `ExportPanel`, `PublishPanel`,
`SubtitleStudio`) load on first use. The dialogs and the theme atelier were
already split.

## What this does not measure

- **Real ASR and a real LLM.** Both are separate processes. The real-VOD table
  above includes ASR; the LLM is still the heuristic stub. Expect roughly
  +0.5 GB for `small.en`, +1.5 GB for `medium.en`, and ~2.0 GB for a 3B
  `llama-server`. `perf.py` prints a reminder when the stub is used.
- **Pick quality on a full VOD.** The two-hour table above measures time and
  memory. It is not a gold set: the only labels cover eleven minutes, and the
  measured full run still selects none of them. Six of its eight picks come
  from a talk-heavy opening, and one remaining phrase is 156 s late even after
  chunking. Exhaustive full-stream labels and a segment-diversity cap are still
  needed.
- **Thermals and battery.** A laptop that throttles after a minute will not
  reproduce the render figure.
- **Cold start.** The backend probes hardware encoders at startup; that probe is
  outside these stage timings.

## Reproducing a regression check

```powershell
$env:PYTHONPATH = "backend"
./.venv/Scripts/python.exe -m pytest -q
./.venv/Scripts/python.exe scripts/perf.py --stub
cd web
npm test
npm run build
```

Compare the analysis table and the gzip sizes. A change that raises peak memory
past a budget prints `OVER` in `perf.py`; that is a failure, not a warning.

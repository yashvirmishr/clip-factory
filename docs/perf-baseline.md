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

This is one eleven-minute excerpt, not a two-hour stream. It does not claim the
same rate for a full VOD, where silence, music and scene changes are less
uniform.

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
- **A full two-hour VOD.** The real-VOD table covers an eleven-minute excerpt with
  regular gameplay. A full stream has longer silence, music and crosstalk, and
  can produce fewer clips over a much longer scene pass.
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

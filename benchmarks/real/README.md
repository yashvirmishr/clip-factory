# Real-VOD fixture

`twitch-2938356893-excerpt.json` is the first pick-quality fixture cut from
real footage rather than the synthetic demo. It covers eleven minutes
(`01:44:00`-`01:55:00`) of a public Twitch Fortnite VOD:

https://www.twitch.tv/videos/2938356893

The video is **not in git**. Eleven minutes of 720p is roughly 370 MB, and a
Twitch VOD is not a stable, licensed test asset. The JSON is a reproducible
record of the labels; bring your own copy of the excerpt to run it.

## Recreate the excerpt

```powershell
.\.venv\Scripts\python.exe -m yt_dlp -f "best[height<=720]" `
  --download-sections "*01:44:00-01:55:00" `
  -o "data/media/real-vod-11m.mp4" `
  "https://www.twitch.tv/videos/2938356893"
```

If a section download is unavailable, download the VOD and cut the same
range with ffmpeg:

```powershell
ffmpeg -ss 6240 -i "./v2938356893.mp4" -t 660 -c copy "data/media/real-vod-11m.mp4"
```

## Score it

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe scripts/goldset.py `
  benchmarks/real/twitch-2938356893-excerpt.json `
  --video data/media/real-vod-11m.mp4 --limit 5
```

This fixture is **not** part of the CI directory (`benchmarks/gold`). CI has
no media and no right to fetch a streamer's VOD. The demo fixture remains the
regression gate; this one is a local reality check.

The labels are deliberately one complete beat each, not whole multi-minute
sequences. The scoring rule gives no partial credit, so a label longer than
a postable clip would fail a pick that covers its middle correctly. The
excerpt starts at `01:44:00` rather than `01:45:00` so every label is past
the 90 s stream-warmup gate; the current reel finds all four beats. An earlier
10-minute cut began at `01:45:00` and scored the FPS beat as a miss: it fell
inside the warmup gate, so that miss measured the excerpt boundary, not the
picker. The fixture starts earlier rather than counting that artifact.

The full two-hour performance run is recorded in
[`docs/perf-baseline.md`](../../docs/perf-baseline.md), not scored here. It is
not a gold set: only the four excerpt beats are labelled, and the full run
misses all four. Six of its eight picks come from a talk-heavy opening, so this
is a selection miss as well as a residual timestamp problem.

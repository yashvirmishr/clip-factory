# Clip Factory

Clip Factory is a local-first cutting room for turning long videos into vertical, captioned shorts.

It ingests a VOD, finds sentence-bounded moments, rejects the obvious failures, asks a model to judge a shortlist, and puts the result in an editor. You review the evidence, adjust the hook and trim, then render a 1080 × 1920 master or hand the whole reel to another editor as a timeline.

![The Review step: ranked reel, monitor and timeline, and the inspector](images/workspace-reel.png)

## The two ideas behind it

**Find with cheap evidence, judge with a model.** Loudness, speech density, scene cuts, chat rate and a hook lexicon decide where to look. Rules reject clips that cannot stand alone. Only the surviving shortlist goes to the language model. The model is a re-ranker, not the detector.

**Show the decision.** Every clip carries the same evidence the pipeline used: signals, a visible scorecard, gate results, the judge's reason, caption pages and trim points. A number you cannot inspect is not useful.

## Start here

| Page | What it covers |
|---|---|
| [Getting Started](Getting-Started.md) | Install, run, and cut a first clip |
| [The Workspace](The-Workspace.md) | The five-step flow, full workspace, inspector, shortcuts and themes |
| [Reviewing Clips](Reviewing-Clips.md) | Read the reel, approve or reject, edit hooks and trims |
| [Rendering and Export](Rendering-and-Export.md) | Captions, framing, MP4 output and NLE handoff |
| [The Editor](The-Editor.md) | FilmCraft inside the app: install, send a rendered clip, get files back |
| [Publishing](Publishing.md) | Upload to YouTube, X, TikTok or Instagram with your own developer app |
| [Learning from your posts](Learning.md) | Connected accounts, engagement labels, the weekly model and coach |
| [Themes](Themes.md) | The theme atelier, built-in themes and authoring |
| [Architecture](Architecture.md) | How the frontend, API and pipeline fit together |
| [API Reference](API-Reference.md) | HTTP endpoints, jobs and data shapes |
| [Development](Development.md) | Tests, builds and where to change things |
| [Performance baseline](../perf-baseline.md) | Measured analysis, render and bundle numbers, and how to reproduce them |
| [Troubleshooting](Troubleshooting.md) | Common failures and what to check |
| [Limitations](Limitations.md) | Deliberate boundaries and current gaps |

## One clip, end to end

1. **Source.** Drop in a local file or paste a Twitch or YouTube VOD URL on the **Source** step.
2. **Analyze.** The source panel predicts the run and its range; a bar across the top and the status bar track it live. The pipeline transcribes, builds candidate windows, runs gates, scores and selects.
3. **Review.** Clips are ranked, searchable and filterable. Each one shows its score and hook. Approve, reject with a reason, rewrite the hook, nudge the trim.
4. **Render.** Pick a caption preset and framing mode. The MP4 is written locally. Hand off finished MP4s, open one in **FilmCraft** (the Editor area) for more editing, or export a bundle with OTIO, FCP7 XML, FCP X XML and SRT/VTT captions.
5. **Publish, then learn.** Send the render to YouTube, X, TikTok or Instagram from the **Publish** step; accounts and the upload queue are listed on that step, and **Publish → Accounts** in the full workspace syncs how posts did.

## What is in the box

| Area | Current capability |
|---|---|
| Sources | Local video, HTTP(S) VODs through `yt-dlp`, SRT/VTT through the API, optional Twitch chat replay |
| Analysis | whisper.cpp or imported subtitles, sentence-bounded windows, scene-cut snapping, deterministic gates, optional LLM shortlist scoring |
| Review | Ranked reel, filters, search, grid/list views, scorecard, signals, gates, hook editing, trim controls, caption word editing, bulk approve/reject, undo/redo for verdicts |
| Monitor | Source preview, caption overlay, hook overlay, 9:16 guides, loop, frame and second stepping |
| Finish | Twelve caption presets with per-clip overrides, three framing strategies, optional face tracking, libass burn-in, -14 LUFS mix, 1080 × 1920 MP4 |
| Handoff | Zip bundle, OTIO, FCP7 XML, FCP X XML, EDL, SRT/VTT; bake to MP4s; media referenced by absolute path |
| Editor | FilmCraft (open source, MIT OR Apache-2.0) installed on demand and opened inside the app; rendered clips are sent straight in, saves download to your Downloads folder |
| Publish | Direct upload from a rendered MP4 to YouTube, X, TikTok or Instagram, durable retry queue, bring-your-own OAuth client |
| Learning | Local decision log and taste re-ranker, connected-account engagement analytics, gated weekly personal model, evidence-based coach suggestions |
| Interface | Guided Source → Analyze → Review → Render → Publish flow with a full Library / Clips / Editor / Publish workspace, resizable floating inspector, command palette, context menus, seven built-in themes |
| Operations | Start/stop the scoring model from Setup, storage use with clear buttons, update check, support bundle |
| Distribution | One-command Windows setup from a checkout; unsigned per-user NSIS installer that bundles Python, the built UI and ffmpeg, whisper.cpp and llama-server |

## Local by default

Clip Factory binds the API to `127.0.0.1`, stores its database and artifacts in a local data directory, and has no telemetry or hosted account. Connected accounts are optional OAuth clients you configure yourself; tokens live in the OS credential store, not in the database. The page requests its default UI typefaces from Google Fonts; offline, it falls back to system fonts. Other network access happens when you import a URL, fetch Twitch chat, download a model or program, install the FilmCraft editor, check for updates, publish or sync a post you started, or apply a custom theme that declares a remote font stylesheet.

The desktop shell and the browser UI both talk to the same local API. The backend is a sidecar, not a hosted service.

## A note on the score

The score is a ranking signal inside this pipeline, not a forecast of views. It combines cheap signals with a model judgement and is gated by structural checks. Use it to order your review, then use your judgement.

---

Clip Factory is a working application and a set of documented trade-offs. Where a capability is deliberately absent, the [Limitations](Limitations.md) page says so rather than implying it exists.

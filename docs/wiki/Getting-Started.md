# Getting Started

This page takes you from a clean checkout to a rendered clip. The application has two processes in development: a FastAPI sidecar and a Vite frontend. `scripts/run.cmd` can also build the frontend and serve everything from one Python process.

## Requirements

| Requirement | Why |
|---|---|
| Python 3.11+ | The API, pipeline and tests |
| Node.js 20.19+ or 22.12+ | Vite 7 and the React frontend |
| ffmpeg and ffprobe on `PATH` | Media probing, audio extraction, rendering and export; the build must include libass. On Windows the app can install a pinned build from Programs, and the installer bundles one |
| A Chromium-based browser or the Electron shell | Video preview and the full workspace |
| Optional: whisper.cpp binary | Real transcription; without it the app can use an API-supplied subtitle file or the deterministic stub. Bundled in the installer and installable from Programs |
| Optional: a local llama.cpp server and a scoring model | LLM re-ranking; the app can start and stop `llama-server` for you with an installed scoring model, or you point it at your own. Without it the labelled heuristic stub is used |
| Optional: `opencv-python-headless` | Face-aware framing (`pip install -r requirements-optional.txt`) |

`yt-dlp` is installed from `requirements.txt` and is only needed for URL imports. Twitch chat replay needs a Twitch VOD URL but no account.

## Install

### Windows

One command creates the virtual environment, installs the requirements, builds
the UI and adds a desktop shortcut:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

It checks for Python 3.11+ and Node 20+, warns when ffmpeg is missing, and is
safe to re-run. Pass `-SkipBuild` to reuse an existing `web\dist`, or
`-NoShortcut` to skip the shortcut.

The manual route:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

cd web
npm install
cd ..
```

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cd web
npm install
cd ..
```

## Run in development

Use two terminals so the frontend can hot-reload while the API stays up.

**Terminal 1 — API**

```powershell
$env:PYTHONPATH = "backend"
$env:CLIPPER_DATA_DIR = "$PWD\data"
.\.venv\Scripts\python.exe -m clipper --port 8756
```

On macOS or Linux:

```bash
PYTHONPATH=backend CLIPPER_DATA_DIR="$PWD/data" .venv/bin/python -m clipper --port 8756
```

`PYTHONPATH=backend` is required. Without it, `python -m clipper` cannot find the package.

**Terminal 2 — frontend**

```bash
cd web
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` to `127.0.0.1:8756`.

### One-command Windows launch

```powershell
.\scripts\run.cmd
```

This builds the frontend when `web\dist` is missing (pass `--rebuild` to force a
fresh build), sets `CLIPPER_DATA_DIR` to the repository's `data` directory,
starts the API on port 8756, and opens the browser. It is the quickest way to run
the production bundle, but it does not hot-reload.

### Build a Windows installer

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-release.ps1
```

The script builds the UI, unpacks a portable Python 3.12 runtime with the
backend requirements into `.build-release\python`, and packages the Electron
shell with electron-builder. The result is
`dist-installer\ClipFactory-Setup-0.1.0.exe` (per-user install, no admin
prompt). It is unsigned, so Windows SmartScreen warns on first launch. Pass
`-SkipWeb` or `-SkipPython` to reuse existing inputs, and `-NoInstall` when
`desktop\node_modules` is already current.

The installed app carries its own Python, the built UI and the pinned ffmpeg,
whisper.cpp and llama-server builds (`.build-release\bundled-tools`, pass
`-SkipTools` to leave them out). Models and the optional FilmCraft editor are
downloaded on demand from the app, so the installer stays small and the
licenses stay with the publisher.

## Run the built app

```bash
cd web
npm run build
cd ..
```

Start the API exactly as above. When `web/dist` exists, FastAPI serves it at the same origin as `/api`; open `http://127.0.0.1:8756`.

### Desktop shell

```bash
cd web
npm run build
cd ../desktop
npm install
npx electron .
```

If Electron exits with `app is undefined`, unset `ELECTRON_RUN_AS_NODE` for that command. The shell starts the Python sidecar and loads the built UI.

## First clip

1. On the **Source** step, choose **Demo stream** for a generated three-minute source, or press **Add source** and paste a file path / VOD URL.
2. Go to **Analyze** and choose **Analyze this source**. The bar shows Listening, Reading speech, Finding moments, Scoring and Picking clips.
3. On **Review**, the selected clip appears in the monitor and the inspector.
4. Approve or reject a few clips. Rejections can carry a short reason, which feeds the local learning loop.
5. On **Render**, pick a caption preset and framing mode, then choose **Render clip**.
6. On **Publish**, send the finished file to a connected destination; the step lists connected accounts and the upload queue, and **Manage accounts** opens the full workspace.
7. Or open **Full workspace → Output** to bake the whole reel, use **Handoff** to export a bundle with OTIO, FCP7 XML, FCP X XML or EDL, or open **Editor** to edit a rendered clip in FilmCraft.

If a source file is moved or renamed, the Library marks it **Missing**. **Source actions → Relink file…** points it at the new location and keeps the analysis, picks and edits. **Source actions → Remove from library…** forgets a source; only files inside `media/` can be deleted with it, and renders plus published posts stay.

If no ASR model or whisper binary is installed, transcription falls back to an API-supplied subtitle file or the deterministic stub. Subtitle import currently has no control in the interface; it is the `subtitle_path` field on `POST /api/sources/{id}/analyze`. If no local LLM server is running, scoring falls back to the labelled `heuristic-stub`. The full workflow still runs and each clip records which backend produced it. Install models when you want real transcription and model judging; see [Hardware and models](#hardware-and-models).

## Hardware and models

Open **Hardware & models** from the rail's **Settings** menu, the setup banner, or **File → Hardware & models**.

The dialog reports CPU, memory, GPU, CUDA/Vulkan, free disk, ffmpeg and the recommended tier. The **Models** shelf lists ASR, VAD, scoring and face-tracking files as cards, with a count of what is installed, what it occupies on disk, and which speech model is listening. Filter by kind or type to find one. The **Programs** section installs ffmpeg, whisper.cpp and llama-server. **Storage** shows what each data folder uses and clears rendered clips, export folders or analysis data on request; imported originals and models are never touched.

- Downloads are resumable and leave a SHA-256 checksum beside the file.
- **Check** asks the file itself, not the list: is it present and readable, does the header match the kind (ggml/GGUF/ONNX), does the recorded checksum still match, and — for speech models — does `whisper-cli` actually load it and transcribe a one-second test tone. Each result is listed separately, and **Check installed** runs them in sequence.
- **Activate** points the pipeline at a downloaded model and persists the choice.
- **Add model** registers anything else you trust: a name, kind, http(s) download URL and file name, with an optional size and SHA-256. Custom entries live in `models/custom-models.json`, download like the shipped ones, and are checked against your SHA-256 when one is given. Remove one with the bin on its card; the file goes with it. A 64-character SHA-256 is the only way to prove a download is the file you intended — without one, Check can only confirm the bytes have not changed since download.
- For any language other than English, download a **multilingual** Whisper model; an `.en` model only ever produces English, whatever language the analysis asks for.
- **Face tracking (YuNet)** has no Activate button: install it and the render picks it up. It also needs `opencv-python-headless` from `requirements-optional.txt`; without that package the app reports why it is not in use.
- **Programs → Install whisper.cpp** fetches the pinned Windows build (the installer bundles it); otherwise put `whisper-cli.exe` in `<data>\bin` or on `PATH`. The dialog reports when the binary is missing.
- The scoring model runner is optional. Under **Scoring**, pick an installed scoring model and press **Start model**; the app starts `llama-server`, waits for it and stops it when the app exits. On Windows install `llama-server` from Programs first. You can still configure your own address with `CLIPPER_LLAMA_URL` or `llama_url` in `config.json`; the environment address wins.
- **Help → About** checks GitHub for a newer release (it links to the page and never installs anything), and **Support bundle** saves a zip with diagnostics, recent jobs and the app log tail for a bug report. **Copy diagnostics** copies the same snapshot as text.

## Where data lives

| Platform | Default data directory |
|---|---|
| Windows | `%APPDATA%\ClipFactory` |
| macOS / Linux | `$XDG_DATA_HOME/ClipFactory` or `~/.local/share/ClipFactory` |
| `scripts\run.cmd` | The repository's `data` folder |

Set `CLIPPER_DATA_DIR` to override it. The directory contains:

| Path | Contents |
|---|---|
| `clipper.sqlite3` | Sources, analyses, decisions, edits, accounts and post metrics, the publish queue, trained models and state |
| `media/` | Source video downloaded from URLs; local files are referenced in place, not copied |
| `artifacts/` | Per-source transcripts, peaks, signals and candidate artifacts |
| `models/` | Downloaded model files, their checksums, and `custom-models.json` for models you added yourself |
| `renders/` | Rendered MP4 masters |
| `exports/` | Baked reel folders written by the handoff flow |
| `filmcraft-web/` | The optional FilmCraft editor, once installed |
| `logs/` | App log and the managed `llama-server.log` |
| `bin/` | Installed or hand-placed binaries such as `ffmpeg`, `whisper-cli` and `llama-server`; first on `PATH` |
| `config.json` | Optional settings overrides |

The Electron shell overrides the data location with Electron's `userData` folder, normally `%APPDATA%/clip-factory-desktop` on Windows. It keeps the desktop library separate from the browser/dev library.

Changing `CLIPPER_DATA_DIR` points the app at a different library. It does not migrate existing sources, and local sources disappear from the new library unless you re-import them.

## Useful startup options

```bash
./.venv/Scripts/python.exe -m clipper --help
./.venv/Scripts/python.exe -m clipper --reload --log-level debug
```

`--reload` is for API development. Keep the Vite server running separately when you use it.

## Next

- Learn the panels and shortcuts in [The Workspace](The-Workspace.md).
- Understand what you are approving in [Reviewing Clips](Reviewing-Clips.md).
- Publish a clip and let the app learn from how it did in [Publishing](Publishing.md) and [Learning from your posts](Learning.md).
- If something refuses to start, use [Troubleshooting](Troubleshooting.md).

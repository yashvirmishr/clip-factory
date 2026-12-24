# The Editor (FilmCraft)

The **Editor** area is a full non-linear video editor inside Clip Factory. It is
[FilmCraft](https://github.com/storytold/filmcraft), an open-source editor (MIT OR
Apache-2.0), shown in a frame from the app's own loopback server. It runs on
this machine and does not upload anything.

## Install

Open **Full workspace → Editor** (`Ctrl 4`). The first time, press **Install
FilmCraft**. The app downloads the pinned web build (version 0.21.1, about
24 MB) from GitHub, checks its published SHA-256 and unpacks it into
`<data>/filmcraft-web`. This needs a connection once. **Remove** deletes that
copy; sources, analysis and rendered clips stay.

The editor needs WebGPU or WebGL2 in the browser. If it cannot start, the
Editor area says so and offers **Reload editor**.

## Send a rendered clip

1. Render a clip on the Render step or in the inspector's Output tab.
2. Open the Editor area, choose the rendered clip in the list at the top and
   press **Send clip**. **Edit in FilmCraft** in the render pane and the Publish
   step does the same in one click.

FilmCraft imports the finished MP4 with its burned-in captions as a project
item. Drop it on the timeline for multitrack edits, effects, titles and colour.

## Files back

The frame runs FilmCraft in host mode. Save, Save a Copy and every Export write
to your browser's **Downloads** folder through the page; the app does not pick
a folder for you. The Editor header shows **unsaved changes** while FilmCraft
has work that is not saved. Reloading or removing the editor drops an unsaved
project, so save it first.

## Handoff without the download

The **Export bundled project** path is unchanged: OTIO, FCP7 XML, FCP X XML,
EDL, SRT/VTT captions and a manifest in one zip, for any editor that opens
them. FilmCraft itself imports `.fcproj` and OTIO through its own **File →
Open** and **Import** menus.

## How it is kept separate

The frame is served from the same loopback origin as the app because FilmCraft's
host bridge only talks to a same-origin parent. Two layers limit what the editor
can do with that shared origin:

- **Sandbox:** the frame allows scripts, same-origin storage and downloads only.
  It cannot submit forms, open popups, navigate the app or start a top-level
  window.
- **Content-Security-Policy:** editor pages may load scripts, styles, images,
  fonts and media from `/editor/` only, and may fetch only from `/editor/`
  (plus `blob:` and `data:`). Every request to `/api` is blocked by the browser,
  so the editor document cannot read or change clips, sources, settings or
  files even though it shares the app's origin.
- **Bridge checks:** the page accepts `filmcraft:*` messages only from the
  editor frame itself, on this origin. A save is accepted only with an
  `ArrayBuffer` of at most 512 MiB, and its name is reduced to a safe file name
  before it reaches your Downloads folder.

On the server, `/api` answers only when the `Host` header names localhost, so a
public site cannot reach it through DNS rebinding. Requests that change state
must come from the app's own origin (or the Vite dev server on port 5173); a
cross-origin page cannot trigger installs, runner start/stop or other changes.
The limits are: since the origin is shared, a broken or malicious editor build
could still read or change the app's page in the browser. The pinned SHA-256
check on install is what keeps the editor build itself trusted.

## Limits

- FilmCraft is a separate open-source project pinned at version 0.21.1. The
  web build is single-threaded, so playback and export are slower than its
  desktop app, and some desktop-only commands (proxies, project manager, mask
  tracking) report an error in the browser build.
- The web build is downloaded on first use; it is not part of the installer.
  The `filmcraft-web-*` release zip is the source; Clip Factory checks its
  hash before unpacking.
- A rendered clip is sent whole and is limited to 512 MiB by FilmCraft's host
  bridge. That is far above a short clip.
- FilmCraft's own limits (codecs in the wild, delivery formats, AI features)
  are described on its project page.

---

Next: [Themes](Themes.md).

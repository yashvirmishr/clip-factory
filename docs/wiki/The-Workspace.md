# The Workspace

Clip Factory is a guided room with a full cutting room behind it. The default
screen walks one source through five **steps** — **Source**, **Analyze**,
**Review**, **Render** and **Publish** — and each step owns the whole window, so
nothing is squeezed into a corner. **Full workspace** in the top right returns
the Library / Clips / Editor / Publish shell with the rail, the Clips tabs and
the floating inspector.

![The Review step: reel, monitor and timeline, and the inspector](images/workspace-reel.png)

## The shell

### Menu bar

**File**, **Edit**, **View**, **Clip** and **Help** contain the main commands.
Commands that need a selection disable themselves instead of failing after a
click. **View** also jumps between the flow steps (`Ctrl 1` / `Ctrl 2` /
`Ctrl 3`) and the Editor (`Ctrl 4`), and between the Clips tabs (`1` / `2` /
`3`). **Edit → Undo last verdict** and **Redo verdict** are there too
(`Ctrl Z` / `Ctrl Shift Z`). **Help → Take the tour** replays the first-run
walkthrough from anywhere.

The right side of the bar has **Full workspace**, the **Command** button and the
keyboard-shortcut button. The command palette is the fastest way to find a
command you have not memorised.

### Step bar and footer

The bar under the menu bar is the whole flow: **Source → Analyze → Review →
Render → Publish**. The active step carries its number, a completed step shows a
check, and a step that needs work first stays locked. Select a step to go back or
forward. The source picker on the right of the bar shows the current file,
duration and a menu to switch or add a source.

The footer names the action for the current step (**Read the speech and find the
moments**, **Make the vertical video**, **Upload and track posts**) and carries
**Back** plus a primary button for the next step. The status bar stays visible
throughout.

### Headers

Every step has one 40 px header. It carries the step number and name, the
source and its format, and the actions for that step — **Re-analyze** on
Review, the output size on Render, the rendered count on Publish. Secondary
controls live inside the panes (filters, search, sort), not in a third strip
across the app.

## Source

![The Source step: sources, player, file facts and analysis quality](images/workspace-library.png)

- **Sources** lists every imported source with duration, size, analyzed state and
  clip count. Select one to load its analysis. The search field narrows the list.
- **Add source** accepts a local path or an HTTP(S) VOD URL. **Demo stream**
  generates a self-contained test source.
- The detail pane shows the player, the file facts, the speech and ranking
  backends, and the pipeline quality. **Re-analyze** re-runs analysis;
  **Open in Clips** jumps to Review with the source selected.
- **Source actions** holds rename, reveal and remove for the selected source.

Analyze, Review, Render and Publish share the same left rail: the source id and
format, the filter chips (All, Approved, Rejected, Unreviewed), search, sort and
the ranked clip cards. A card shows its hook, timecode, score and quick
approve/reject controls. The selected card is outlined in the accent colour.

## Analyze

The Analyze step predicts the run before it starts and reports it live. Press
**Analyze this source**; the source panel names the cost and its range, the bar
across the top and the status bar both report the same clock, and the activity
card lists what the run has found.

## Review

The Review step puts three panes side by side: the rail, the monitor with the
timeline underneath, and the inspector. The monitor plays the source, draws the
hook and caption overlays, turns on 9:16 guides, loops and steps frames. The
timeline below it lays the whole source out as an audio envelope with ranked
clip blocks; click a block to select it, double-click for the monitor.

### Inspector

The right panel is always about the current clip. It has four tabs:

| Tab | Contents |
|---|---|
| **Properties** | Final score, hook editor, signal bars, clip facts, quality scorecard, gates, trim, transcript window |
| **Captions** | Caption pages with timings, characters per second, line layout and warnings; **Edit words** changes page text, **Reset** returns to the transcript |
| **Coach** | Evidence-backed suggestions, each with preview, apply and undo |
| **Output** | Caption preset, framing, render action, rendered preview, handoff formats |

Collapse it with `Ctrl+B`. Below 1240 px the inspector column narrows to a rail
and the panes reflow; the full workspace turns the inspector into a drawer over
the stage instead.

## Render

![The Render step: rail, monitor and timeline, and the render pane](images/flow-render.png)

The Render step keeps the rail, monitor and timeline, and gives the right side
to the render pane: caption preset, framing strategy, render quality and the
**Render clip** button. The selected clip's rendered file replaces the form
once it exists, with the size, duration and a preview. **Edit in FilmCraft**
sends the file to the Editor area. Finished renders stay on disk, so the Render
and Publish steps still show them after a reload. **Next: Publish** becomes
available with the file.

## Publish

![The Publish step: rendered clips on the left, the file and destination on the right](images/flow-publish.png)

The Publish step lists every clip with its render state. Choose a rendered clip
to see its MP4 and the upload panel: destination, the OAuth client fields and
**Connect**. Below it, **Accounts** lists connected accounts and **Upload queue**
shows recent posts; **Manage accounts** opens the full Publish workspace. A clip
with no render points back to Render instead. See [Publishing](Publishing.md).

## Full workspace

**Full workspace** (top right) toggles the older shell: a narrow rail on the left
switches **Library**, **Clips**, **Editor** and **Publish** areas, each with one
header and only its own panes.

| Area | What it holds | Shortcut |
|---|---|---|
| **Library** | Source list, ingest form, source player, facts and analysis quality | `Ctrl+1` |
| **Clips** | The reel, the monitor and timeline, and the clip inspector | `Ctrl+2` |
| **Editor** | FilmCraft: an in-app video editor for a rendered clip | `Ctrl+4` |
| **Publish** | Upload queue, connected accounts, performance and learning | `Ctrl+3` |

The **Publish** icon carries a badge while uploads are queued or running. The
gear at the bottom of the rail opens **This computer**, **Theme studio**,
**Keyboard shortcuts** and **About**. **View → Guided flow** returns to the
five steps.

The Clips area keeps the older tabbed centre:

| Tab | Purpose |
|---|---|
| **Clips** | The ranked reel: filters, search, list/grid views, approve and reject |
| **Monitor** | Source preview, hook and caption overlays, 9:16 guides, transport and clip actions |
| **Timeline** | The source audio envelope, ranked clip markers and playhead; click to select, double-click for the monitor |

Switch with `1`, `2`, `3`, or by clicking a tab. The tab counts update as clips
are reviewed. Below 1240 px the inspector becomes a drawer over the stage so the
reel keeps its width; `Esc` closes it.

## Publish areas

In the full workspace, the **Queue** tab lists upload jobs with state, attempts,
age and retry; it refreshes itself while a job is in flight. **Accounts**
connects YouTube, X, TikTok and Instagram and shows measured posts.
**Performance** holds the re-ranker's growth, warnings, clip quality and the
local learning dataset. See [Publishing](Publishing.md) and
[Learning from your posts](Learning.md).

## Watching a long analysis

Before you start, the source panel names the cost: "10 min on this machine,
possibly 8 min to 29 min." The middle figure is the expected run and the outer
two are the honest range, because transcription cost follows how much is
*said*, not how long the file is. A talk-dense hour can cost four times what
a quiet one does, so a single number would be a lie. See the estimator section
of `docs/perf-baseline.md` for the measurements behind it, and note that every
figure assumes the machine is otherwise idle.

Once a run starts, progress appears twice on purpose: a bar across the top of
the workspace and the summary in the status bar. Both report the same clock,
`elapsed · remaining · total`, and that clock is wall time, so it keeps moving
while a single stage is busy rather than freezing until the next update.

| Part of the bar | What it tells you |
|---|---|
| Five stage labels | Listening, reading speech, finding moments, scoring, picking clips |
| Filled portion | Overall position, weighted by how long each stage really takes |
| `elapsed · remaining · total` | Wall clock, live |
| Detail line | The exact step, including `transcribed 7/14 chunks` |
| **Cancel** | Stops the run; a cache already written is kept |

Long transcription reports once per 12-minute chunk, so the chunk counter is
the finer-grained signal during that stage. Reloading the page does not lose
the run: the app re-attaches to it. Closing the app stops it, because the
work happens in the local server.

### The activity card

A bar says how far along a stage is. It cannot say what the run is *doing*,
which is the only question anyone has during a ten-minute wait. So a card
opens in the bottom-right corner for long runs and answers it directly:

| Part of the card | What it tells you |
|---|---|
| Stage name and step | The phase being worked on, and the exact step inside it |
| `elapsed` | A clock that ticks every half second from the server's last report |
| `about N left` | What remains of the pre-flight estimate; after it passes, the card says how far past it you are |
| Stage rail | The five stages, with the current one lit |
| **What it has found** | A log of real numbers from the run, newest last |

Every line in the log comes from the backend as it is computed, so it is a
record of what happened rather than an animation standing in for one:

```
67% of the audio track is speech
10,826 words in 1,405 utterances, heard as en
900 sentence-aligned moments
121 of 900 survived the gates
judging the top 30 distinct moments
weighing: "Holy shit, this is sick . Pop off . Okay . - Can you change my mouse ..."
kept 10, dropped 20 for overlap or quality
```

During transcription the log gains a line per finished chunk -
`listened to 24:00 of 2:46:49 (2/14 chunks)` - which is the most honest answer
to "how much longer" that the run can give. During scoring it quotes the
moment the model is judging, which is as close to seeing it think as a local
run gets.

The card is not a dialog: it does not block the workspace, and analysis keeps
running behind it. **Hide** collapses it back to the bar, where **Details**
brings it back. The card also stays readable after a run ends, so a finished
or failed run can be reviewed rather than just disappearing.

Each finished run is scored against what was predicted for it, and the median
of recent ratios quietly corrects later estimates for this machine.

## Status bar

The bottom rail reports the current activity and progress, the selected source
and clip, the active engines, the theme swatch (also the entry to the theme
atelier) and the inspector toggle.

## Panels that behave like panels

- Drag the splitter beside the inspector to resize it; the width persists.
- Collapse the inspector without losing its tab.
- **View → Float inspector** detaches it into a movable window. Drag its bar,
  resize from the lower-right corner, double-click the bar or use the dock
  button to return.
- **Edit → Reset layout** restores the default layout, widths and tabs.
- Step, mode, area, tab choice, filters, sort order, view mode, inspector tab
  and monitor settings are saved to `localStorage` under
  `clip-factory.workspace.v2`.
- Themes have their own store under `clip-factory.theme.v1`.

At narrow widths the shell compacts around the stage. Steps stay one click away
in the step bar, and the inspector can float over the stage rather than
squeezing it.

## Commands and menus

Every menu command is also a palette command. **Ctrl/Cmd+K** opens the palette;
type a few letters and press Enter. Results are grouped by File, Edit, Go, View,
Clip and Help.

Right-click a clip card for its context menu: select, open on the monitor,
approve, reject, render, copy the hook or copy the timecode. The same commands
appear in the **Clip** menu.

## Keyboard shortcuts

Shortcuts are ignored while you are typing in a hook, trim or search field.

### Workspace

| Action | Keys |
|---|---|
| Command palette | `Ctrl/Cmd+K` |
| Library / Clips / Editor / Publish (full workspace) | `Ctrl 1` / `Ctrl 2` / `Ctrl 4` / `Ctrl 3` |
| Toggle inspector | `Ctrl/Cmd+B` |
| Clips / Monitor / Timeline (full workspace) | `1` / `2` / `3` |
| Shortcut reference | `?` |

### Review

| Action | Keys |
|---|---|
| Next / previous clip | `J` / `K` |
| Approve selected clip | `A` |
| Reject selected clip | `X` |
| Render selected clip | `R` |
| Undo last verdict / redo verdict | `Ctrl Z` / `Ctrl Shift Z` |
| Bulk approve, reject or clear every clip shown | **All shown…** in the reel toolbar |
| Dismiss the rejection bar / drawer | `Esc` |

### Monitor

| Action | Keys |
|---|---|
| Play / pause | `Space` |
| Step one second | `←` / `→` |
| Step five seconds | `Shift+←` / `Shift+→` |
| Step one frame | `,` / `.` |
| Loop selected clip | `L` |

## Themes

Open the theme atelier from the swatch in the status bar, the rail's Settings
menu, or **View → Theme studio**. The Marketplace applies a theme immediately;
the Studio edits one with a live preview. Built-in themes cover light, dark and
neutral rooms, and custom themes are stored locally. **Dark Pro** is the
default.

See [Themes](Themes.md) for the interface and the theme file format.

## What is intentionally not here

There is no track stack, keyframe editor, effects panel or timeline trimming
surface. The timeline is for reading the selected clip, not for building a
multi-track sequence. Finishing belongs in the render flow, the Editor area
(see [The Editor](The-Editor.md)) or the editor you hand the project to.

---

Next: [Reviewing Clips](Reviewing-Clips.md).

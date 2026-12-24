# Your first clip

The first run takes about four minutes. The app walks through the same steps as
a tour, and every step can be skipped.

## 1. One long video in

The app opens on the **Source** step. Press **Add source**. Drop a file onto the
window or pick one from disk, or paste a Twitch or YouTube VOD link. The app
reads whatever you give it and keeps it, so the same video works on every later
launch.

## 2. Is this computer ready?

Three checks, and two usually already pass:

- **Video tools** — ffmpeg. Without it nothing can be cut. Setup offers to
  install it.
- **Reading speech** — a speech model plus the small program that runs it.
  Skip it and clips are cut from a stand-in transcript: usable, but the words
  will not match.
- **Judging clips** — a ranking model runner. Optional. The built-in rules work.

Nothing here blocks you. Press **Continue** and fix what you like later, from
**Help → This computer**.

## 3. Let it watch the whole thing

Open **Analyze** and press **Analyze this source**. Before it starts, the source
panel names the expected cost and its range; the estimate comes from measured
runs on this machine, not a guess. During the run a bar across the top and the
status bar both name the current step in plain words: Listening, Reading speech,
Finding moments, Scoring, Picking clips, with a live elapsed and remaining
clock. A four-minute video takes under a minute on a laptop.

## 4. Read what it found

The **Review** step lists what it kept. Each card shows the hook, what the model
noticed, and the score. Open one to see the full picture in the inspector.

## 5. You get the last word

**Approve** what you would post. **Reject** what you would not, and pick a reason.
Every rejection teaches the ranking, so the next analysis lands closer to your
taste. Nothing is deleted.

## 6. Make the file

**Render** writes a vertical MP4 with burned-in captions next to your project.
**Export bundle** is for taking the edit into another editor.

## Moving or removing a source

If the file moves or is renamed, its row gets a **Missing** badge. Press
**Relink file** and paste the new path; the analysis, picks and edits follow.
A file of a different length is refused, so captions cannot drift.

**Source actions → Remove from library…** forgets the source and its analysis.
If the file came from a VOD download and lives in the app's media folder, the
dialog also offers to delete it. Files you imported from your own drive are
always left alone. Renders and published posts survive either way.

## If something is wrong

- **No speech model:** clips still appear, from a stand-in transcript. Setup says
  so, and so does the inspector.
- **No ffmpeg:** analysis can run, but cutting and rendering cannot. Use
  **Install** in the Video tools row, then press **Check again**.
- **Model runner unreachable:** scoring falls back to the built-in rules. The
  address box in **Help → This computer** tells you whether it can see a runner.

# UI revamp — Dark Pro editor with a guided flow

This is the working spec for the interface revamp. It replaces the old
three-area workspace look with a dark, desktop-class editor and a five-step
flow. The work is rebuilt in place so every phase can ship with a green build.

## Decisions

- **Direction:** dark pro editor. Deep graphite surfaces, one accent for
  selection and primary actions, compact chrome, the monitor as the brightest
  object on screen.
- **Structure:** guided flow with five steps: **Source → Analyze → Review →
  Render → Publish**. The full Library / Clips / Publish workspace stays one
  click away behind **Full workspace** in the menu bar.
- **Code approach:** rebuild in place, piece by piece. Keep components,
  behaviour, commands, shortcuts, local storage keys and the first-run tour.
- **Themes:** keep the nine-seed theme system and the studio. The default
  built-in theme is now **Dark Pro**; the other six themes stay.

## Design rules

1. **One token source.** Every colour, radius and font on the new surfaces
   comes from the active theme tokens. No new hard-coded palette.
2. **Readable type scale.** Body 13px, small 11.5px, label/mono 10px minimum.
   The 6–9.5px sizes in the old studio and model list are defects.
3. **One control height.** 28px standard, 24px small, 34–38px for primary
   flow actions.
4. **No override stacks.** New surfaces are styled in `web/src/ui/flow.css`
   and `web/src/theme/preview.css`. Old override layers are removed as their
   screens are rebuilt.
5. **Copy follows `docs/copy-guidelines.md`.** Everyday words; name what it
   does; a short error names what happened and the action that fixes it.

## The flow

| Step | Screen | Ready when | Notes |
|---|---|---|---|
| 1 Source | LibraryArea (sources, ingest, player, facts) | always | Adding a source moves to Analyze |
| 2 Analyze | FlowAnalyze (estimate, live progress, facts, summary) | a source is selected | Starting analysis stays here |
| 3 Review | Clips area (reel + monitor/timeline + inspector) | analysis exists | Approve / reject teaches the ranking |
| 4 Render | FlowRender (clip rail, monitor + timeline, render pane) | a clip is selected | Reached by the Render action; render starts in the render pane |
| 5 Publish | FlowPublish (clip rail with render state, rendered file, PublishPanel) | a source is selected | Leads to rendered clips; full workspace keeps PublishArea (queue, accounts, performance) |

`Full workspace` toggles the old Rail + area shell. The active step is saved in
`clip-factory.workspace.v2`.

## Phases

- [x] **Phase 0 — Spec.** This document.
- [x] **Phase 1 — First slice:**
  - Dark Pro theme and default.
  - Flow bar with step states (current / done / next / locked) and source picker.
  - Analyze step with live clock, phases, facts log and ready summary.
  - Theme preview redrawn on the flow shell.
  - Menu bar mode toggle.
- [x] **Phase 2 — Foundation.**
  - `ui/tokens.css`: the one token layer (Dark Pro fallbacks, type scale, sizes, radii, motion, focus, depth).
  - `ui/base.css`: reset, element defaults, focus and type helpers; no global control sizes.
  - `ui/primitives.css`: all shared controls (buttons, icon buttons, fields, selects, segmented, pills, tabs, menus, modals, palettes, toasts, panels, empty states, chips).
  - `styles.css` is the single owner of surfaces; `ui/system.css` is deleted and the old `.tp-*` theme preview rules are gone.
  - Fixed the broken CSS blocks (missing `@media`, stray `}` and malformed `&:focus` rules) and removed unused old-shell selectors.
  - CSS import order lives in `main.tsx`; `library.css` now uses the same token scale.
- [x] **Phase 3 — Review step.**
  - `flow/FlowReview.tsx`: one Review workspace with the clip rail, monitor above the timeline and the inspector side by side; no view tabs.
  - Review header with step label, source name and meta, Fetch chat, Re-analyze and the compact inspector toggle.
  - Selecting, approving and rejecting clips updates all panes in place.
  - `flow/FlowFooter.tsx`: Back and Next at the bottom of every step, with the reason shown when Next is locked.
- [x] **Phase 4 — Render and Publish steps.**
  - `flow/FlowStepView.tsx`: shared step header and pane grid for Review, Render and Publish.
  - `flow/FlowRender.tsx`: clip rail, monitor above the timeline (hidden at compact widths) and a dedicated render pane with preset, framing, quality, progress and result. No tabs.
  - `flow/FlowPublish.tsx`: clip rail that marks rendered clips, a preview of the rendered file and the publish form for it. A clip without a render points back to Render.
  - The Render step is ticked once the selected clip has a rendered file this session. Full workspace keeps the old Clips area and PublishArea.
- [x] **Phase 5 — Secondary screens.**
  - Type floor: no UI text below 10px in the stylesheets. Raised the 6–9.5px sizes across `theme/theme.css`, `ui/primitives.css`, `ui/tour.css`, `ui/flow.css`, `components/library.css` and `styles.css`. `theme/preview.css` keeps its 6px base because the theme miniature is a scaled drawing, not text.
  - Theme studio: toolbar, cards, action rail and studio fields use the scale (search 11.5px, inputs 13px, chips 11.5px, hints and notes 11.5px, labels 10px). Studio buttons use the shared button size.
  - Setup and models, tour, dialogs (about, shortcuts, command palette, context menu, URL sheet, source dialogs), work screen and publish insights use the same floor and the shared control heights.
- [x] **Phase 6 — Cleanup.** Delete dead CSS, refresh screenshots and wiki.
  - Removed the unused `.tabs-workspace` rules, `.panel-actions`, `@keyframes slide-right`, the `variant` prop on `workspace/Tabs.tsx` and the unused `--u-*`/theme tokens (`--u-h-toolbar`, `--u-fs-display`, `--u-gutter`, `--transition-medium`, `--transition-slow`, `--dot`, `--grid`, `--stage-warn`).
  - Refreshed `docs/wiki/images/` against the new UI: `workspace-library.png` (Source step), `workspace-reel.png` (Review step), `theme-atelier.png`, plus `flow-render.png` and `flow-publish.png`; deleted the stale unreferenced `docs/ui-*.png` and `docs/render-frame.png`.
  - Updated the wiki for the guided flow: Home, The Workspace, Getting Started, Your First Clip, Reviewing Clips, Rendering and Export, Publishing, Themes and Troubleshooting, plus the README screenshot and the theme count.

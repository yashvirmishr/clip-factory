import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type { RenderResult } from '../components/RenderPanel'
import type { Clip, SourceRow } from '../types'
import { Icon } from '../workspace/Icon'
import { SourceMeta, Spinner } from '../workspace/ui'
import { FlowStepView } from './FlowStepView'

const PublishPanel = lazy(() =>
  import('../components/PublishPanel').then((module) => ({ default: module.PublishPanel })),
)

interface FlowPublishProps {
  source: SourceRow | null
  sourceId: string
  clips: Clip[]
  selectedClip: Clip | null
  /** Rendered files from this session, by clip id. */
  renderedClips: Record<string, RenderResult>
  onSelectClip: (clipId: string) => void
  onGoRender: () => void
  onNotify: (kind: 'ok' | 'error' | 'info', message: string) => void
  /** Jump to the FilmCraft editor with this clip. */
  onOpenEditor?: (clipId: string) => void
  /** Jump to the full Publish workspace for accounts and queue management. */
  onOpenWorkspacePublish?: () => void
  columns: string
}

interface ConnectedAccount {
  id: string
  platform: string
  handle?: string
  display_name?: string
  external_id?: string
}

function clipLabel(clip: Clip): string {
  return clip.llm?.title || clip.llm?.hook || clip.text
}

function rankLabel(clip: Clip): string {
  return clip.rank ? String(clip.rank).padStart(2, '0') : '—'
}

/**
 * Step 5 of the guided flow. The rail lists every clip with its render state;
 * the pane publishes the rendered file of the selected clip, or points back to
 * Render when that clip has no file yet.
 */
export function FlowPublish({
  source,
  sourceId,
  clips,
  selectedClip,
  renderedClips,
  onSelectClip,
  onGoRender,
  onNotify,
  onOpenEditor,
  onOpenWorkspacePublish,
  columns,
}: FlowPublishProps) {
  const renderedCount = clips.filter((clip) => renderedClips[clip.id]).length
  const result = selectedClip ? renderedClips[selectedClip.id] : undefined
  const [accounts, setAccounts] = useState<ConnectedAccount[]>([])
  const [jobs, setJobs] = useState<Array<Record<string, unknown>>>([])

  // Opening the step with an unrendered clip selected jumps to the first
  // rendered one. A click in the rail sets `manual`, so an unrendered pick stays.
  const manual = useRef(false)
  useEffect(() => {
    if (manual.current) return
    if (selectedClip && renderedClips[selectedClip.id]) return
    const first = clips.find((clip) => renderedClips[clip.id])
    if (first && first.id !== selectedClip?.id) onSelectClip(first.id)
  }, [clips, renderedClips, selectedClip, onSelectClip])

  useEffect(() => {
    let live = true
    void api
      .accounts()
      .then((payload) => {
        if (live) setAccounts(payload.accounts)
      })
      .catch(() => {})
    void api
      .publishJobs(5)
      .then((payload) => {
        if (live) setJobs(payload.jobs)
      })
      .catch(() => {})
    return () => {
      live = false
    }
  }, [sourceId, renderedCount])

  return (
    <FlowStepView
      label="Publish"
      eyebrow="Step 5 · Publish"
      title={source?.name ?? 'No source'}
      meta={
        source ? (
          <SourceMeta source={source} className="flow-pane-meta">
            {renderedCount} of {clips.length} rendered
          </SourceMeta>
        ) : null
      }
      columns={columns}
    >
      <aside className="flow-pane-rail" aria-label="Clips to publish">
        <div className="publish-rail-head">
          <span className="label">Clips</span>
          <span className="publish-rail-count num">
            {renderedCount} rendered
          </span>
        </div>
        <div className="publish-rail-scroll">
          <div className="publish-rail-list" role="list">
            {clips.map((clip) => {
              const rendered = renderedClips[clip.id]
              const selected = selectedClip?.id === clip.id
              return (
                <button
                  type="button"
                  role="listitem"
                  key={clip.id}
                  className="publish-rail-item"
                  data-selected={selected ? 'true' : undefined}
                  data-rendered={rendered ? 'true' : undefined}
                  onClick={() => {
                    manual.current = true
                    onSelectClip(clip.id)
                  }}
                >
                  <span className="publish-rail-rank num">{rankLabel(clip)}</span>
                  <span className="publish-rail-main">
                    <span className="publish-rail-hook">{clipLabel(clip)}</span>
                    <span className="publish-rail-state">
                      {rendered ? `Rendered · ${rendered.duration.toFixed(1)}s` : 'Not rendered'}
                    </span>
                  </span>
                  {rendered ? (
                    <span className="publish-rail-check" aria-hidden="true">
                      <Icon name="check" size={13} />
                    </span>
                  ) : null}
                </button>
              )
            })}
          </div>
        </div>
      </aside>

      <main className="flow-publish-pane" aria-label="Publish clip">
        <div className="publish-pane-scroll">
          <div className="publish-pane-inner">
            {selectedClip && result ? (
              <>
                <div className="publish-file">
                  <video
                    src={result.url}
                    controls
                    preload="metadata"
                    aria-label={`Rendered clip ${rankLabel(selectedClip)}`}
                  />
                  <div className="publish-file-meta">
                    <span className="label">Rendered clip</span>
                    <b>{clipLabel(selectedClip)}</b>
                    <span className="num publish-file-name">{result.filename}</span>
                    <span className="num">
                      {result.duration.toFixed(1)}s
                      {result.bytes ? ` · ${(result.bytes / 1_000_000).toFixed(1)} MB` : ''}
                      {result.width && result.height ? ` · ${result.width}×${result.height}` : ''}
                    </span>
                    {onOpenEditor ? (
                      <button
                        type="button"
                        className="btn sm ghost publish-edit-btn"
                        onClick={() => onOpenEditor(selectedClip.id)}
                      >
                        <Icon name="scissors" size={13} />
                        Edit in FilmCraft
                      </button>
                    ) : null}
                  </div>
                </div>
                <Suspense
                  fallback={
                    <div className="panel-loading">
                      <Spinner label="Opening publishing" />
                    </div>
                  }
                >
                  <PublishPanel
                    sourceId={sourceId}
                    clip={selectedClip}
                    rendered={result}
                    onNotify={onNotify}
                  />
                </Suspense>
              </>
            ) : (
              <div className="publish-empty">
                <Icon name={selectedClip ? 'film' : 'upload'} size={22} />
                <h2>
                  {selectedClip
                    ? `Clip ${rankLabel(selectedClip)} is not rendered yet`
                    : clips.length
                      ? 'No clips are rendered yet'
                      : 'No clips yet'}
                </h2>
                <p>
                  {selectedClip
                    ? 'Publishing uploads the finished MP4. Render this clip first, then come back here.'
                    : 'Pick a clip in Review or Render, render it, then publish the MP4 here.'}
                </p>
                <button type="button" className="btn primary" onClick={onGoRender}>
                  <Icon name="sparkles" size={13} />
                  Open Render
                </button>
              </div>
            )}

            <section className="flow-publish-extras" aria-label="Accounts and upload queue">
              <div className="publish-extra">
                <header className="section-head">
                  <div>
                    <span className="label">Accounts</span>
                    <h3>Where this posts</h3>
                  </div>
                  {onOpenWorkspacePublish ? (
                    <button type="button" className="btn sm ghost" onClick={onOpenWorkspacePublish}>
                      Manage accounts
                    </button>
                  ) : null}
                </header>
                {accounts.length ? (
                  <ul className="publish-account-list">
                    {accounts.map((account) => (
                      <li key={account.id}>
                        <span className="pill ok">{account.platform}</span>
                        <span>
                          {account.handle
                            ? `@${account.handle}`
                            : account.display_name || account.external_id || 'Connected'}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="panel-note">
                    No accounts are connected yet. Open Publish to connect YouTube, X, TikTok or Instagram.
                  </p>
                )}
              </div>
              <div className="publish-extra">
                <header className="section-head">
                  <div>
                    <span className="label">Upload queue</span>
                    <h3>Recent posts</h3>
                  </div>
                </header>
                {jobs.length ? (
                  <ul className="publish-queue-list">
                    {jobs.map((job) => {
                      const status = String(job.status || '')
                      const meta = (job.metadata || {}) as { title?: string; caption?: string }
                      const title = String(meta.title || meta.caption || job.platform || 'Post')
                      const error = String(job.error || '')
                      return (
                        <li key={String(job.id)}>
                          <span
                            className="pill"
                            data-tone={
                              status === 'done' ? 'ok' : status === 'error' || status === 'failed' ? 'danger' : 'warn'
                            }
                          >
                            {status}
                          </span>
                          <span className="publish-queue-title">{title.slice(0, 52)}</span>
                          {error ? <span className="warn">{error.slice(0, 80)}</span> : null}
                        </li>
                      )
                    })}
                  </ul>
                ) : (
                  <p className="panel-note">No uploads yet. Publish a rendered clip to start the queue.</p>
                )}
              </div>
            </section>
          </div>
        </div>
      </main>
    </FlowStepView>
  )
}

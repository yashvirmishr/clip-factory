import { useEffect, useRef, useState } from 'react'
import { formatClock, formatTime } from '../api'
import type { Analysis, Estimation, JobState, SourceRow } from '../types'
import { Icon } from '../workspace/Icon'

export interface FlowPhase {
  id: string
  label: string
  stages: string[]
}

interface FlowAnalyzeProps {
  source: SourceRow | null
  analysis: Analysis | null
  job: JobState | null
  phases: FlowPhase[]
  phaseStates: Record<string, string>
  estimate: Estimation | null
  onAnalyze: () => void
  onCancel: () => void
  onReview: () => void
  onPickSource: () => void
  onOpenSetup: () => void
}

function span(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return 'a moment'
  if (seconds < 60) return `${Math.max(5, Math.ceil(seconds / 5) * 5)} sec`
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest ? `${hours} hr ${rest} min` : `${hours} hr`
}

/**
 * Step 2 of the guided flow. A run is not a thin bar: this screen names the
 * stage being worked on, keeps a real clock, lists the facts the run has found
 * so far, and ends on a summary with one clear next action.
 */
export function FlowAnalyze({
  source,
  analysis,
  job,
  phases,
  phaseStates,
  estimate,
  onAnalyze,
  onCancel,
  onReview,
  onPickSource,
  onOpenSetup,
}: FlowAnalyzeProps) {
  const active = Boolean(job && (job.status === 'running' || job.status === 'queued'))
  const [elapsed, setElapsed] = useState(job?.elapsed || 0)
  const seed = useRef({ base: job?.elapsed || 0, at: Date.now() })
  const feedRef = useRef<HTMLOListElement>(null)
  const facts = job?.facts ?? []

  useEffect(() => {
    seed.current = { base: job?.elapsed || 0, at: Date.now() }
    setElapsed(job?.elapsed || 0)
  }, [job?.id, job?.elapsed])

  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => {
      const drift = (Date.now() - seed.current.at) / 1000
      setElapsed(seed.current.base + drift)
    }, 500)
    return () => window.clearInterval(timer)
  }, [active, job?.id])

  useEffect(() => {
    const node = feedRef.current
    if (node) node.scrollTop = node.scrollHeight
  }, [facts.length])

  if (!source) {
    return (
      <section className="flow-view flow-analyze" aria-label="Analyze">
        <div className="analyze-panel analyze-panel--ready">
          <span className="analyze-mark" aria-hidden="true">
            <Icon name="film" size={24} />
          </span>
          <span className="analyze-kicker">Step 2 · Analyze</span>
          <h1>Pick a video first</h1>
          <p>
            Add or select a source in the Source step. This step then reads its speech and finds the
            moments worth posting.
          </p>
          <div className="analyze-cta">
            <button type="button" className="btn primary analyze-run" onClick={onPickSource}>
              Go to Source
            </button>
          </div>
        </div>
      </section>
    )
  }

  const estimateSeconds = estimate?.seconds ?? null
  const remaining =
    active && estimateSeconds && estimateSeconds > elapsed ? estimateSeconds - elapsed : null
  const pct = Math.round((job?.pct ?? 0) * 100)
  const activePhase = phases.find((phase) => phaseStates[phase.id] === 'active')
  const ranked = analysis ? analysis.candidates.filter((clip) => clip.rank).length : 0
  const quality = analysis ? Math.round(analysis.reel_quality * 100) : 0

  const head = (
    <header className="flow-view-head">
      <div className="flow-view-title">
        <span className="flow-eyebrow">Step 2 · Analyze</span>
        <h1>{source.name}</h1>
      </div>
      <div className="flow-view-meta num">
        <span>{formatTime(source.duration)}</span>
        <span aria-hidden="true">·</span>
        <span>
          {source.width}×{source.height}
        </span>
        {estimateSeconds ? (
          <>
            <span aria-hidden="true">·</span>
            <span>about {span(estimateSeconds)}</span>
          </>
        ) : null}
      </div>
    </header>
  )

  let panel
  if (job && job.status === 'error') {
    panel = (
      <div className="analyze-panel analyze-panel--ready" data-tone="danger" role="alert">
        <span className="analyze-mark" aria-hidden="true">
          <Icon name="alert" size={24} />
        </span>
        <span className="analyze-kicker">Analysis stopped</span>
        <h2>The run could not finish</h2>
        <p>{job.error || 'The local engine reported an error without a message.'}</p>
        <div className="analyze-cta">
          <button type="button" className="btn primary analyze-run" onClick={onAnalyze}>
            <Icon name="refresh" size={14} />
            Try again
          </button>
          <button type="button" className="btn ghost" onClick={onOpenSetup}>
            <Icon name="sliders" size={14} />
            Hardware &amp; models
          </button>
        </div>
      </div>
    )
  } else if (active && job) {
    panel = (
      <div className="analyze-panel" data-status={job.status}>
        <div className="analyze-head">
          <div>
            <span className="analyze-kicker">{job.status === 'queued' ? 'Queued' : 'Working'}</span>
            <h2>
              {job.status === 'queued'
                ? 'Waiting for a free slot'
                : (activePhase?.label ?? 'Working')}
            </h2>
            <p>{job.detail || job.stage}</p>
          </div>
          <div className="analyze-clock" aria-live="off">
            <span className="analyze-clock-label">elapsed</span>
            <span className="analyze-clock-value">{formatClock(elapsed)}</span>
            {remaining !== null ? (
              <span className="analyze-clock-rest">about {formatClock(remaining)} left</span>
            ) : estimateSeconds ? (
              <span className="analyze-clock-rest">
                past the {formatClock(estimateSeconds)} estimate
              </span>
            ) : null}
          </div>
        </div>

        <div className="analyze-track" aria-hidden="true">
          <i style={{ width: `${pct}%` }} />
        </div>

        <ol className="analyze-phases">
          {phases.map((phase) => (
            <li className="analyze-phase" key={phase.id} data-state={phaseStates[phase.id] ?? 'idle'}>
              <span className="analyze-phase-dot" aria-hidden="true" />
              {phase.label}
            </li>
          ))}
        </ol>

        <div className="analyze-feed-wrap">
          <span className="analyze-feed-label">
            <Icon name="sparkles" size={11} />
            what it has found
          </span>
          {facts.length ? (
            <ol className="analyze-feed" ref={feedRef}>
              {facts.map((line, index) => (
                <li
                  key={`${index}-${line}`}
                  className="analyze-fact"
                  data-latest={index === facts.length - 1 ? 'true' : undefined}
                >
                  <span className="analyze-fact-mark" aria-hidden="true" />
                  <span>{line}</span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="analyze-note">Reading the file. Facts appear here as the run learns them.</p>
          )}
        </div>

        <footer className="analyze-foot">
          <span className="analyze-pct">{pct}%</span>
          <span className="analyze-foot-note">
            You can keep working. This runs on this computer in the background.
          </span>
          <button
            type="button"
            className="btn sm ghost"
            disabled={job.cancelling}
            onClick={onCancel}
          >
            {job.cancelling ? 'Cancelling…' : 'Cancel'}
          </button>
        </footer>
      </div>
    )
  } else if (analysis) {
    panel = (
      <div className="analyze-panel analyze-panel--ready" data-tone="ok">
        <span className="analyze-mark" aria-hidden="true">
          <Icon name="check" size={26} />
        </span>
        <span className="analyze-kicker">Analysis ready</span>
        <h2>{ranked ? `${ranked} ${ranked === 1 ? 'clip' : 'clips'} found` : 'No clip passed the checks'}</h2>
        <p>
          {ranked
            ? 'Review the ranked clips next. Approve what you would post and reject what you would not.'
            : 'The run finished but no moment survived the checks. Re-analyze with a stronger model, or read the warnings below.'}
        </p>
        <dl className="analyze-facts">
          <div>
            <dt>Clips</dt>
            <dd className="num">{ranked}</dd>
          </div>
          <div>
            <dt>Quality</dt>
            <dd className="num">{quality}%</dd>
          </div>
          <div>
            <dt>Speech</dt>
            <dd>{analysis.asr_backend || '—'}</dd>
          </div>
          <div>
            <dt>Ranking</dt>
            <dd>{analysis.llm_backend || '—'}</dd>
          </div>
        </dl>
        {analysis.warnings.length ? (
          <ul className="analyze-warnings">
            {analysis.warnings.map((warning) => (
              <li className="analyze-warning" key={warning}>
                <Icon name="alert" size={13} />
                <span>{warning}</span>
              </li>
            ))}
          </ul>
        ) : null}
        <div className="analyze-cta">
          <button type="button" className="btn primary analyze-run" onClick={onReview}>
            Review clips
            <Icon name="chevron-right" size={14} />
          </button>
          <button type="button" className="btn ghost" data-tour="analyze" onClick={onAnalyze}>
            <Icon name="refresh" size={14} />
            Re-analyze
          </button>
        </div>
      </div>
    )
  } else {
    panel = (
      <div className="analyze-panel analyze-panel--ready">
        <span className="analyze-mark" aria-hidden="true">
          <Icon name="sparkles" size={26} />
        </span>
        <span className="analyze-kicker">Ready to read the tape</span>
        <h2>Find the moments worth posting</h2>
        <p>
          Analysis reads the speech on this computer, finds the moments that stand alone and ranks
          them. Nothing leaves this machine.
        </p>
        {estimate ? (
          <p className="analyze-eta">
            <Icon name="clock" size={13} />
            About {span(estimate.seconds)} on this machine
            {span(estimate.low) !== span(estimate.high)
              ? `, possibly ${span(estimate.low)} to ${span(estimate.high)}`
              : ''}
            .{estimate.assumptions.transcript_cached ? ' Reuses the saved transcript.' : ''}
          </p>
        ) : null}
        <div className="analyze-cta">
          <button
            type="button"
            className="btn primary analyze-run"
            data-tour="analyze"
            onClick={onAnalyze}
          >
            <Icon name="sparkles" size={15} />
            Analyze this source
          </button>
          <button type="button" className="btn ghost" onClick={onOpenSetup}>
            <Icon name="sliders" size={14} />
            Hardware &amp; models
          </button>
        </div>
      </div>
    )
  }

  return (
    <section
      className="flow-view flow-analyze"
      aria-label="Analyze"
      aria-live={active ? 'polite' : undefined}
    >
      {head}
      {panel}
    </section>
  )
}

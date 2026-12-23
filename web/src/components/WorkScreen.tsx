import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { formatClock } from '../api'
import type { JobState } from '../types'
import { Icon } from '../workspace/Icon'

export interface WorkPhase {
  id: string
  label: string
  stages: string[]
}

interface WorkScreenProps {
  job: JobState
  phases: WorkPhase[]
  phaseStates: Record<string, string>
  /** Seconds the run is expected to take, from the pre-flight estimate. */
  total: number | null
  onHide: () => void
  onCancel: () => void
}

/**
 * The screen you get while a long analysis runs.
 *
 * A bar answers "how far"; it cannot answer "what is happening", which is
 * the only question anyone has during a ten-minute wait. So this shows the
 * stage being worked on, a clock that actually advances, and the facts the run
 * has discovered so far - how many words it heard, how many moments it found,
 * how many survived the gates. Every line comes from the backend, so it is a
 * record of what happened, not an animation pretending to be one.
 */
export function WorkScreen({
  job,
  phases,
  phaseStates,
  total,
  onHide,
  onCancel,
}: WorkScreenProps) {
  // The server reports elapsed on each update; between updates the clock must
  // still move, so tick locally from the last value we were told.
  const [elapsed, setElapsed] = useState(job.elapsed || 0)
  const seed = useRef({ base: job.elapsed || 0, at: Date.now() })
  useEffect(() => {
    seed.current = { base: job.elapsed || 0, at: Date.now() }
    setElapsed(job.elapsed || 0)
  }, [job.elapsed])
  useEffect(() => {
    if (job.status !== 'running' && job.status !== 'queued') return
    const timer = window.setInterval(() => {
      const drift = (Date.now() - seed.current.at) / 1000
      setElapsed(seed.current.base + drift)
    }, 500)
    return () => window.clearInterval(timer)
  }, [job.status, job.elapsed])

  const facts = job.facts ?? []
  const feedRef = useRef<HTMLOListElement>(null)
  useEffect(() => {
    const node = feedRef.current
    if (node) node.scrollTop = node.scrollHeight
  }, [facts.length])

  const finished = job.status !== 'running' && job.status !== 'queued'
  const remaining = !finished && total && total > elapsed ? total - elapsed : null
  const pct = Math.round(job.pct * 100)
  const active = phases.find((phase) => phaseStates[phase.id] === 'active')
  const headline =
    job.status === 'error'
      ? 'Analysis failed'
      : job.status === 'cancelled'
        ? 'Cancelled'
        : job.status === 'done'
          ? 'Finished'
          : job.status === 'queued'
            ? 'Waiting for a free slot'
            : (active?.label ?? 'Working')
  // A job that is running always has a stage; the eyebrow names it so the card
  // cannot claim to be waiting while the server says otherwise.
  const eyebrow =
    job.status === 'error'
      ? 'Stopped'
      : job.status === 'done'
        ? 'Done'
        : job.status === 'cancelled'
          ? 'Cancelled'
          : job.status === 'queued'
            ? 'Queued'
            : 'Working'

  return createPortal(
    <div className="work-screen" data-status={job.status} role="dialog" aria-modal="false" aria-label="Analysis progress">
      <div className="work-card">
        <header className="work-head">
          <div className="work-title">
            <span className="work-eyebrow">
              <Icon name="activity" size={12} />
              {eyebrow}
            </span>
            <h2>{headline}</h2>
            <p className="work-sub">{job.detail || job.stage}</p>
          </div>
          <div className="work-clock" aria-live="off">
            <span className="work-clock-label">elapsed</span>
            <span className="work-clock-value num">{formatClock(elapsed)}</span>
            {remaining !== null ? (
              <span className="work-clock-rest">about {formatClock(remaining)} left</span>
            ) : total ? (
              <span className="work-clock-rest">past the {formatClock(total)} estimate</span>
            ) : null}
          </div>
        </header>

        <div className="work-track" aria-hidden="true">
          <i style={{ width: `${pct}%` }} />
        </div>

        <ol className="work-phases">
          {phases.map((phase) => {
            const state = phaseStates[phase.id] ?? 'idle'
            return (
              <li key={phase.id} className="work-phase" data-state={state}>
                <span className="work-dot" />
                <span>{phase.label}</span>
              </li>
            )
          })}
        </ol>

        <div className="work-feed-wrap">
          <div className="work-feed-label">
            <Icon name="sparkles" size={11} /> what it has found
          </div>
          {facts.length ? (
            <ol className="work-feed" ref={feedRef}>
              {facts.map((line, index) => (
                <li key={`${index}-${line}`} className="work-fact" data-latest={index === facts.length - 1}>
                  <span className="work-fact-mark" aria-hidden="true" />
                  <span className="work-fact-text">{line}</span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="work-empty">
              Reading the file. Facts appear here as the run learns them.
            </p>
          )}
        </div>

        <footer className="work-foot">
          <span className="work-pct num">{pct}%</span>
          <span className="work-hint">
            {job.status === 'error'
              ? job.error
              : finished
                ? `took ${formatClock(elapsed)}`
                : 'You can keep working; this runs in the background.'}
          </span>
          <button type="button" className="btn sm ghost" onClick={onHide}>
            <Icon name="minus" size={12} /> Hide
          </button>
          {job.status === 'running' || job.status === 'queued' ? (
            <button type="button" className="btn sm ghost" disabled={job.cancelling} onClick={onCancel}>
              {job.cancelling ? 'Cancelling…' : 'Cancel'}
            </button>
          ) : null}
        </footer>
      </div>
    </div>,
    document.body,
  )
}
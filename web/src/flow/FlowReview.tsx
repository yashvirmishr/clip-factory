import type { ReactNode } from 'react'
import type { SourceRow } from '../types'
import { Icon } from '../workspace/Icon'
import { SourceMeta } from '../workspace/ui'
import { FlowStepView } from './FlowStepView'

interface FlowReviewProps {
  source: SourceRow | null
  clipCount: number
  busy: boolean
  /** Shown as a Fetch chat button when the source needs chat data. */
  onFetchChat?: () => void
  onAnalyze: () => void
  /** Compact-width inspector button; supplied by the parent shell. */
  inspectorToggle?: ReactNode
  /** CSS grid columns for the three panes: rail, stage and optional inspector. */
  columns: string
  reel: ReactNode
  stage: ReactNode
  inspector: ReactNode
}

/**
 * Step 3 of the guided flow. One workspace, no tabs: the clip list sits on the
 * left, the monitor above the timeline in the middle and the inspector on the
 * right. At narrow widths the inspector opens as a drawer from the header.
 */
export function FlowReview({
  source,
  clipCount,
  busy,
  onFetchChat,
  onAnalyze,
  inspectorToggle,
  columns,
  reel,
  stage,
  inspector,
}: FlowReviewProps) {
  return (
    <FlowStepView
      label="Review"
      eyebrow="Step 3 · Review"
      title={source?.name ?? 'No source'}
      meta={
        source ? (
          <SourceMeta source={source} className="flow-pane-meta">
            {clipCount} {clipCount === 1 ? 'clip' : 'clips'}
          </SourceMeta>
        ) : null
      }
      actions={
        <>
          {onFetchChat ? (
            <button type="button" className="btn sm ghost" disabled={busy} onClick={onFetchChat}>
              <Icon name="activity" size={13} />
              Fetch chat
            </button>
          ) : null}
          <button type="button" className="btn sm" disabled={!source || busy} onClick={onAnalyze}>
            <Icon name="refresh" size={13} />
            Re-analyze
          </button>
          {inspectorToggle}
        </>
      }
      columns={columns}
    >
      <aside className="flow-pane-rail" aria-label="Clip list">
        {reel}
      </aside>
      <main className="flow-pane-stage" aria-label="Clip workspace">
        {stage}
      </main>
      {inspector}
    </FlowStepView>
  )
}

import type { ReactNode } from 'react'
import type { SourceRow } from '../types'
import { SourceMeta } from '../workspace/ui'
import { FlowStepView } from './FlowStepView'

interface FlowRenderProps {
  source: SourceRow | null
  clipCount: number
  columns: string
  reel: ReactNode
  /** Monitor above the timeline; left out at compact widths. */
  stage?: ReactNode
  /** Render settings, progress and the finished file. */
  pane: ReactNode
}

/**
 * Step 4 of the guided flow. Pick a clip on the left, check it against the
 * monitor and timeline, and render it from the right pane. No tabs: the render
 * controls stay on screen while the clip changes.
 */
export function FlowRender({ source, clipCount, columns, reel, stage, pane }: FlowRenderProps) {
  return (
    <FlowStepView
      label="Render"
      eyebrow="Step 4 · Render"
      title={source?.name ?? 'No source'}
      meta={
        source ? (
          <SourceMeta source={source} className="flow-pane-meta">
            {clipCount} {clipCount === 1 ? 'clip' : 'clips'}
          </SourceMeta>
        ) : null
      }
      columns={columns}
    >
      <aside className="flow-pane-rail" aria-label="Clip list">
        {reel}
      </aside>
      {stage ? (
        <main className="flow-pane-stage" aria-label="Clip preview">
          {stage}
        </main>
      ) : null}
      <aside className="flow-render-pane" aria-label="Render settings">
        {pane}
      </aside>
    </FlowStepView>
  )
}

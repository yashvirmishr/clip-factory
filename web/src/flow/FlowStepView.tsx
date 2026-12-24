import type { ReactNode } from 'react'

interface FlowStepViewProps {
  /** Accessible name of the step screen. */
  label: string
  /** Small step caption, e.g. "Step 4 · Render". */
  eyebrow: string
  title: string
  meta?: ReactNode
  actions?: ReactNode
  /** CSS grid columns for the panes. */
  columns: string
  children: ReactNode
}

/**
 * Shell shared by the guided steps that show panes side by side: a step header
 * over a grid of rail, stage and side panes. Review, Render and Publish use it.
 */
export function FlowStepView({ label, eyebrow, title, meta, actions, columns, children }: FlowStepViewProps) {
  return (
    <section className="flow-step-view" aria-label={label}>
      <header className="flow-pane-head">
        <div className="flow-pane-title">
          <span className="flow-eyebrow">{eyebrow}</span>
          <h1>{title}</h1>
        </div>
        {meta}
        {actions ? <div className="flow-pane-actions">{actions}</div> : null}
      </header>
      <div className="flow-pane-body" style={{ gridTemplateColumns: columns }}>
        {children}
      </div>
    </section>
  )
}

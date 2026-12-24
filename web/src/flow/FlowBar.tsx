import type { SourceRow } from '../types'
import { Icon } from '../workspace/Icon'
import { SourcePicker } from '../workspace/SourcePicker'

export type FlowStep = 'source' | 'analyze' | 'review' | 'render' | 'publish'

export interface FlowStepInfo {
  id: FlowStep
  label: string
  hint: string
  /** Why the step is locked, shown while its input is missing. */
  need: string
}

export const FLOW_STEPS: FlowStepInfo[] = [
  { id: 'source', label: 'Source', hint: 'Add or pick a video', need: '' },
  {
    id: 'analyze',
    label: 'Analyze',
    hint: 'Read the speech and find the moments',
    need: 'Add a source or pick one first.',
  },
  {
    id: 'review',
    label: 'Review',
    hint: 'Check clips, captions and hooks',
    need: 'Run the analysis first.',
  },
  { id: 'render', label: 'Render', hint: 'Make the vertical video', need: 'Pick a clip first.' },
  { id: 'publish', label: 'Publish', hint: 'Upload and track posts', need: 'Pick a source first.' },
]

interface FlowBarProps {
  step: FlowStep
  ready: Record<FlowStep, boolean>
  done: Record<FlowStep, boolean>
  onStep: (step: FlowStep) => void
  sources: SourceRow[]
  selectedId: string | null
  onSelectSource: (source: SourceRow) => void
  onOpenLibrary: () => void
}

/**
 * The guided flow is the primary navigation: five steps in the order a clip is
 * made, with the source picker beside them. The full workspace stays one click
 * away in the menu bar.
 */
export function FlowBar({
  step,
  ready,
  done,
  onStep,
  sources,
  selectedId,
  onSelectSource,
  onOpenLibrary,
}: FlowBarProps) {
  return (
    <header className="flowbar">
      <nav className="flow-steps" aria-label="Workflow steps">
        <ol>
          {FLOW_STEPS.map((item, index) => {
            const current = item.id === step
            const complete = done[item.id] && !current
            const locked = !ready[item.id]
            const state = current ? 'current' : complete ? 'done' : locked ? 'locked' : 'next'
            return (
              <li key={item.id} className="flow-step-wrap">
                <button
                  type="button"
                  className="flow-step"
                  data-state={state}
                  disabled={locked && !current}
                  aria-current={current ? 'step' : undefined}
                  title={locked ? item.need : item.hint}
                  onClick={() => onStep(item.id)}
                >
                  <span className="flow-step-num">
                    {complete ? <Icon name="check" size={11} /> : index + 1}
                  </span>
                  <span className="flow-step-label">{item.label}</span>
                </button>
                {index < FLOW_STEPS.length - 1 ? (
                  <span
                    className="flow-step-line"
                    data-done={complete ? 'true' : undefined}
                    aria-hidden="true"
                  />
                ) : null}
              </li>
            )
          })}
        </ol>
      </nav>
      <div className="flowbar-right">
        <SourcePicker
          sources={sources}
          selectedId={selectedId}
          onSelect={onSelectSource}
          onOpenLibrary={onOpenLibrary}
        />
      </div>
    </header>
  )
}

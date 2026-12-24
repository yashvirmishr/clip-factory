import { Icon } from '../workspace/Icon'
import { FLOW_STEPS, type FlowStep } from './FlowBar'

interface FlowFooterProps {
  step: FlowStep
  ready: Record<FlowStep, boolean>
  onStep: (step: FlowStep) => void
}

/**
 * Guided step footer: Back and Next at the bottom of every flow step, so the
 * flow can be walked without the top bar. Next stays disabled until the next
 * step is reachable and says what is missing.
 */
export function FlowFooter({ step, ready, onStep }: FlowFooterProps) {
  const index = FLOW_STEPS.findIndex((item) => item.id === step)
  const prev = FLOW_STEPS[index - 1]
  const next = FLOW_STEPS[index + 1]
  const nextReady = next ? ready[next.id] : false

  return (
    <footer className="flow-footer" aria-label="Step navigation">
      <button
        type="button"
        className="btn ghost flow-footer-btn"
        disabled={!prev}
        onClick={() => prev && onStep(prev.id)}
      >
        <Icon name="chevron-left" size={15} />
        Back
      </button>
      <span className="flow-footer-note">
        {next ? (nextReady ? next.hint : next.need) : 'Last step'}
      </span>
      {next ? (
        <button
          type="button"
          className="btn primary flow-footer-btn"
          disabled={!nextReady}
          onClick={() => onStep(next.id)}
        >
          Next: {next.label}
          <Icon name="chevron-right" size={15} />
        </button>
      ) : null}
    </footer>
  )
}

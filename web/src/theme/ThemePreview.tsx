import type { CSSProperties } from 'react'
import { themeStyle } from './compile'
import type { ThemeDefinition } from './types'

interface ThemePreviewProps {
  theme: ThemeDefinition
  size?: 'card' | 'large'
}

/**
 * A scale model of the workspace, not a screenshot. Every surface and mark is
 * painted from the selected theme's compiled variables so the marketplace can
 * show a truthful preview before a theme is applied.
 *
 * It draws the guided-flow shell: menu bar, five-step flow bar, clip bin,
 * monitor with timeline and the inspector.
 */
export function ThemePreview({ theme, size = 'card' }: ThemePreviewProps) {
  return (
    <div
      className={`theme-preview theme-preview--${size}`}
      style={themeStyle(theme) as CSSProperties}
      aria-hidden="true"
    >
      <div className="tpr-menubar">
        <span className="tpr-mark">
          <i />
          <i />
          <i />
        </span>
        <span className="tpr-brand">Clip Factory</span>
        <span className="tpr-menus">
          <i />
          <i />
          <i />
          <i />
        </span>
        <span className="tpr-gap" />
        <span className="tpr-command">
          <i />
        </span>
      </div>

      <div className="tpr-flow">
        {['done', 'current', 'next', 'next', 'locked'].map((state, index) => (
          <span className="tpr-step" key={index} data-state={state}>
            <span className="tpr-step-dot" />
            <span className="tpr-step-bar" />
          </span>
        ))}
      </div>

      <div className="tpr-body">
        <aside className="tpr-bin">
          <span className="tpr-bin-head" />
          {[true, false, false].map((active, index) => (
            <span key={index} className={active ? 'tpr-row tpr-row--active' : 'tpr-row'}>
              <i className="tpr-thumb" />
              <span className="tpr-lines">
                <b />
                <i />
              </span>
            </span>
          ))}
        </aside>

        <div className="tpr-centre">
          <div className="tpr-stage">
            <div className="tpr-screen">
              <span className="tpr-hook">“You will not believe what happened next.”</span>
              <span className="tpr-screen-meta">01 / 06</span>
              <span className="tpr-play" />
            </div>
          </div>
          <div className="tpr-timeline">
            <span className="tpr-wave" />
            <i className="tpr-playhead" />
          </div>
        </div>

        <aside className="tpr-inspector">
          <span className="tpr-eyebrow" />
          <span className="tpr-score">82</span>
          <span className="tpr-line tpr-line--wide" />
          <span className="tpr-line" />
          <span className="tpr-line tpr-line--short" />
          <span className="tpr-field" />
          <span className="tpr-field tpr-field--short" />
          <span className="tpr-primary" />
        </aside>
      </div>

      <div className="tpr-status">
        <span className="tpr-status-dot" />
        <span className="tpr-status-text tpr-status-text--strong" />
        <span className="tpr-status-gap" />
        <span className="tpr-status-text" />
        <span className="tpr-status-text tpr-status-text--short" />
      </div>
    </div>
  )
}

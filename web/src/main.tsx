import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { ErrorBoundary } from './workspace/ErrorBoundary'
import './styles/fonts.css'
import './ui/tokens.css'
import './ui/base.css'
import './ui/primitives.css'
import './styles.css'
import './components/library.css'
import './theme/theme.css'
import './theme/preview.css'
import './ui/flow.css'
import './ui/tour.css'
import './ui/editor.css'

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </StrictMode>,
)

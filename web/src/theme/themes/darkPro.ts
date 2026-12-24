import type { ThemeDefinition } from '../types'

export const darkPro: ThemeDefinition = {
  id: 'dark-pro',
  name: 'Dark Pro',
  author: 'Clip Factory',
  description: 'Deep graphite, steel hairlines and a warm amber accent. A cutting room built for long nights.',
  scheme: 'dark',
  tags: ['Dark', 'Editor', 'Default'],
  seeds: {
    canvas: '#0c0e11',
    surface: '#14171c',
    ink: '#e9ecf1',
    accent: '#ffb454',
    stage: '#050608',
    stageInk: '#f2f3f6',
    ok: '#5fd08a',
    warn: '#e9b44c',
    danger: '#ff6b6b',
  },
  fonts: {
    ui: "'Familjen Grotesk', 'Segoe UI', system-ui, sans-serif",
    display: "'Instrument Serif', Georgia, serif",
    mono: "'DM Mono', 'Cascadia Mono', ui-monospace, monospace",
  },
  radius: 4,
}

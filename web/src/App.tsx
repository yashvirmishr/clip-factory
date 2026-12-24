import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, formatClock, formatTimecode, pollUntilDone, watchJob } from './api'
import type {
  Analysis,
  Estimation,
  ChatStatus,
  Clip,
  Hardware,
  JobState,
  LearnState,
  Peaks,
  Readiness,
  SourceInfo,
  SourcePreview,
  SourceRow,
  LanguageEntry,
  Verdict,
} from './types'
import { Inspector, type InspectorTab } from './components/Inspector'
import { LibraryArea } from './components/LibraryArea'
import { Monitor, type MonitorHandle, type OverlayMode } from './components/Monitor'
import { PublishArea } from './components/PublishArea'
import { RenderPanel, type RenderResult } from './components/RenderPanel'
import { Reel, REJECT_REASONS, type ClipFilter, type ClipSort, type ClipView } from './components/Reel'
import { Timeline } from './components/Timeline'
import { RelinkDialog, RemoveDialog } from './components/SourceDialogs'
import { UrlSheet, type UrlChoice } from './components/UrlSheet'
import { WorkScreen } from './components/WorkScreen'
import { FlowAnalyze, type FlowPhase } from './flow/FlowAnalyze'
import { FlowBar } from './flow/FlowBar'
import { FlowPublish } from './flow/FlowPublish'
import { FlowRender } from './flow/FlowRender'
import { FlowReview } from './flow/FlowReview'
import type { FlowStep } from './flow/FlowBar'
import { FlowFooter } from './flow/FlowFooter'
import { CommandPalette } from './workspace/CommandPalette'
import { ContextMenu } from './workspace/ContextMenu'
import { Icon } from './workspace/Icon'
import { InspectorFrame, type FloatRect } from './workspace/InspectorFrame'
import { MenuBar } from './workspace/MenuBar'
import { setPlayhead } from './workspace/playhead'
import { Rail, type Area } from './workspace/Rail'
import { Resizer } from './workspace/Resizer'
import { SourcePicker } from './workspace/SourcePicker'
import { StatusBar } from './workspace/StatusBar'
import type { AppCommand, MenuDefinition } from './workspace/types'
import { useMediaQuery } from './workspace/useMediaQuery'
import { usePersistentState } from './workspace/usePersistentState'
import { IconButton, Segmented, SourceMeta } from './workspace/ui'
import { useTheme } from './theme/useTheme'
import { TourOverlay } from './tour/TourOverlay'
import { useTour } from './tour/useTour'
import type { TourActionId } from './tour/types'

// Secondary surfaces load on first use: the triage view should not pay for the
// theme studio, setup and about dialogs before anyone opens them.
const ThemeAtelier = lazy(() =>
  import('./theme/ThemeAtelier').then((module) => ({ default: module.ThemeAtelier })),
)
const SetupModal = lazy(() =>
  import('./components/SetupModal').then((module) => ({ default: module.SetupModal })),
)
const AboutDialog = lazy(() =>
  import('./workspace/AboutDialog').then((module) => ({ default: module.AboutDialog })),
)
const ShortcutsDialog = lazy(() =>
  import('./workspace/ShortcutsDialog').then((module) => ({ default: module.ShortcutsDialog })),
)
const EditorArea = lazy(() =>
  import('./components/EditorArea').then((module) => ({ default: module.EditorArea })),
)

const PHASES: FlowPhase[] = [
  { id: 'audio', label: 'Listening', stages: ['audio'] },
  { id: 'transcribe', label: 'Reading speech', stages: ['transcribe', 'align'] },
  { id: 'signals', label: 'Finding moments', stages: ['windows', 'signals', 'gates'] },
  { id: 'score', label: 'Scoring', stages: ['score'] },
  { id: 'select', label: 'Picking clips', stages: ['select', 'done'] },
]

const CHAT_PHASES = [{ id: 'chat', label: 'Chat', stages: ['chat'] }]

interface Toast {
  id: number
  kind: 'ok' | 'error' | 'info'
  message: string
}

type CentreTab = 'reel' | 'monitor' | 'timeline'

interface LayoutState {
  area: Area
  rightWidth: number
  rightOpen: boolean
  inspectorFloating: boolean
  floatRect: FloatRect
  centreTab: CentreTab
  inspectorTab: InspectorTab
  clipFilter: ClipFilter
  clipSort: ClipSort
  clipView: ClipView
  clipQuery: string
  monitorOverlay: OverlayMode
  monitorLoop: boolean
  monitorGuides: boolean
  flowMode: boolean
  flowStep: FlowStep
}

type VerdictHistoryEntry = { sourceId: string; clipId: string; prev: Verdict | undefined }

interface ContextState {
  x: number
  y: number
  label: string
  items: Array<AppCommand | null>
}

const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value))

function defaultFloatRect(): FloatRect {
  const width = typeof window === 'undefined' ? 1480 : window.innerWidth
  const height = typeof window === 'undefined' ? 940 : window.innerHeight
  return {
    x: Math.max(16, width - 432),
    y: 92,
    width: 400,
    height: clamp(height - 170, 420, 760),
  }
}

const DEFAULT_LAYOUT: LayoutState = {
  area: 'library',
  rightWidth: 400,
  rightOpen: true,
  inspectorFloating: false,
  floatRect: defaultFloatRect(),
  centreTab: 'reel',
  inspectorTab: 'properties',
  clipFilter: 'all',
  clipSort: 'rank',
  clipView: 'list',
  clipQuery: '',
  monitorOverlay: 'hook',
  monitorLoop: false,
  monitorGuides: false,
  flowMode: true,
  flowStep: 'source',
}

// Guided steps and workspace areas map onto each other, so either mode can be
// saved as the source of truth and the other one follows.
function stepForArea(area: Area): FlowStep {
  return area === 'library' ? 'source' : area === 'clips' ? 'review' : 'publish'
}

function areaForStep(step: FlowStep): Area {
  return step === 'publish' ? 'publish' : step === 'review' || step === 'render' ? 'clips' : 'library'
}

const MENUS: MenuDefinition[] = [
  { id: 'file', label: 'File', items: ['file.import', 'file.fetchChat', '-', 'file.exportBundle', '-', 'file.setup'] },
  {
    id: 'edit',
    label: 'Edit',
    items: [
      'edit.searchSources',
      'edit.searchClips',
      '-',
      'edit.copyHook',
      'edit.copyTimecode',
      'edit.copyTranscript',
      '-',
      'edit.undo',
      'edit.redo',
      '-',
      'edit.resetWorkspace',
    ],
  },
  {
    id: 'view',
    label: 'View',
    items: [
      'view.library',
      'view.clips',
      'view.editor',
      'view.publish',
      '-',
      'view.palette',
      'view.themes',
      '-',
      'view.toggleInspector',
      'view.floatInspector',
      '-',
      'view.reel',
      'view.monitor',
      'view.timeline',
      '-',
      'view.inspectorProperties',
      'view.inspectorCaptions',
      'view.inspectorOutput',
    ],
  },
  {
    id: 'clip',
    label: 'Clip',
    items: [
      'clip.analyze',
      '-',
      'clip.approve',
      'clip.reject',
      'clip.render',
      '-',
      'clip.next',
      'clip.previous',
    ],
  },
  { id: 'help', label: 'Help', items: ['help.tour', 'help.shortcuts', 'help.setup', 'help.about'] },
]

function phaseStates(job: JobState | null, phases: typeof PHASES = PHASES): Record<string, string> {
  if (!job) return {}
  const finished = job.status === 'done'
  const index = phases.findIndex((phase) => phase.stages.includes(job.stage))
  return Object.fromEntries(
    phases.map((phase, i) => {
      if (finished) return [phase.id, 'done']
      if (index === -1) return [phase.id, 'idle']
      if (i < index) return [phase.id, 'done']
      if (i === index) return [phase.id, 'active']
      return [phase.id, 'idle']
    }),
  )
}

export default function App() {
  const [layout, setLayout] = usePersistentState<LayoutState>('clip-factory.workspace.v2', DEFAULT_LAYOUT)
  const compact = useMediaQuery('(max-width: 1240px)')
  const panelStateBeforeCompact = useRef<{ rightOpen: boolean } | null>(null)
  const theme = useTheme()

  const [sources, setSources] = useState<SourceRow[]>([])
  const [removeTarget, setRemoveTarget] = useState<SourceRow | null>(null)
  const [relinkTarget, setRelinkTarget] = useState<SourceRow | null>(null)
  // Whether the library was empty on the first load. The first-run tour keys
  // off this rather than the current count, so deleting the last source does
  // not reopen onboarding.
  const [startedEmpty, setStartedEmpty] = useState<boolean | null>(null)
  const firstSourceLoad = useRef(true)
  // Reopen the source from the last session; the effect below falls back to the
  // first analyzed source when that file is gone. (Clips re-seed from its rank list.)
  const [selectedSourceId, setSelectedSourceId] = usePersistentState<string | null>(
    'clip-factory.source.v1',
    null,
  )
  const hydratedSourceRef = useRef<string | null>(null)
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  // Pre-flight runtime estimate for the selected source. Held here rather than
  // in the Library so the status bar can compare elapsed against it mid-run.
  const [estimate, setEstimate] = useState<Estimation | null>(null)
  const [learn, setLearn] = useState<LearnState | null>(null)
  const [peaks, setPeaks] = useState<Peaks | null>(null)
  const [job, setJob] = useState<JobState | null>(null)
  // The work screen is open for a long run, and stays wherever the user put it
  // for the rest of that run.
  const [workOpen, setWorkOpen] = useState(false)
  const [chat, setChat] = useState<ChatStatus | null>(null)
  const [selectedClipId, setSelectedClipId] = useState<string | null>(null)
  const [verdicts, setVerdicts] = useState<Record<string, Verdict>>({})
  const [rejecting, setRejecting] = useState<string | null>(null)
  // Verdict history for Undo and Redo. Other edits keep their own local undo.
  const undoStackRef = useRef<VerdictHistoryEntry[]>([])
  const redoStackRef = useRef<VerdictHistoryEntry[]>([])
  // The playhead lives in its own store so playback does not re-render the app.
  const [seekRequest, setSeekRequest] = useState<{ seconds: number; nonce: number } | null>(null)
  const [captions, setCaptions] = useState<import('./types').Captions | null>(null)
  const [captionsLoading, setCaptionsLoading] = useState(false)
  // Bumped when the same clip's pages change server-side (a trim re-cuts words).
  const [captionsNonce, setCaptionsNonce] = useState(0)
  const [renderRequest, setRenderRequest] = useState<{ clipId: string; nonce: number } | null>(null)
  // Rendered files from this session, by clip id. Publish lists them.
  const [renderedClips, setRenderedClips] = useState<Record<string, RenderResult>>({})
  const [setupOpen, setSetupOpen] = useState(false)
  // First-run tour: progress is persisted, readiness is fetched on demand.
  const tour = useTour()
  // A durable "already seen" bit lives with the app data, not this browser
  // profile: the same install is opened as localhost, 127.0.0.1 and the
  // desktop shell, and each origin has its own localStorage.
  const [tourSeen, setTourSeen] = useState<boolean | null>(null)
  const tourSeenSent = useRef(false)
  const [readiness, setReadiness] = useState<Readiness | null>(null)
  const [readinessError, setReadinessError] = useState<string | null>(null)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const [aboutOpen, setAboutOpen] = useState(false)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [themesOpen, setThemesOpen] = useState(false)
  const [contextMenu, setContextMenu] = useState<ContextState | null>(null)
  const [hardware, setHardware] = useState<Hardware | null>(null)
  const [hardwareError, setHardwareError] = useState<string | null>(null)
  const [toasts, setToasts] = useState<Toast[]>([])
  const [ingestPath, setIngestPath] = useState('')
  const [urlPreview, setUrlPreview] = useState<SourcePreview | null>(null)
  const [urlLanguages, setUrlLanguages] = useState<LanguageEntry[]>([])
  const [urlBusy, setUrlBusy] = useState(false)
  const [ingesting, setIngesting] = useState(false)
  const [version, setVersion] = useState('0.1')
  const [engine, setEngine] = useState<'checking' | 'online' | 'offline'>('checking')
  const [engineError, setEngineError] = useState('')

  const toastId = useRef(0)
  const jobSourceRef = useRef<string | null>(null)
  const monitorRef = useRef<MonitorHandle>(null)

  const pushToast = useCallback((kind: Toast['kind'], message: string) => {
    const id = (toastId.current += 1)
    setToasts((current) => [...current, { id, kind, message }])
    window.setTimeout(() => {
      setToasts((current) => current.filter((toast) => toast.id !== id))
    }, 4600)
  }, [])

  const probeEngine = useCallback(async () => {
    try {
      const payload = await api.health()
      setVersion(payload.version)
      setEngine('online')
      setEngineError('')
    } catch (failure) {
      const raw = (failure as Error).message || ''
      // The Vite proxy and the packaged app report a missing sidecar differently.
      setEngineError(
        /failed to fetch|networkerror|500|econnrefused/i.test(raw)
          ? 'No response from 127.0.0.1:8756'
          : raw,
      )
      setEngine('offline')
    }
  }, [])

  const refreshSources = useCallback(async () => {
    try {
      const rows = await api.sources()
      setSources(rows)
      if (firstSourceLoad.current) {
        firstSourceLoad.current = false
        setStartedEmpty(rows.length === 0)
      }
    } catch (error) {
      pushToast('error', `Could not list sources: ${(error as Error).message}`)
    }
  }, [pushToast])

  const refreshLearn = useCallback(async () => {
    try {
      setLearn(await api.learn())
    } catch {
      /* the learning panel simply stays empty */
    }
  }, [])

  const selectSource = useCallback(
    async (sourceId: string, preserveTab = false) => {
      hydratedSourceRef.current = sourceId
      setSelectedSourceId(sourceId)
      setAnalysis(null)
      setPeaks(null)
      setSelectedClipId(null)
      setVerdicts({})
      setPlayhead(0)
      setChat(null)
      setCaptions(null)
      setRenderRequest(null)
      setRenderedClips({})
      setJob(null)
      setRejecting(null)
      if (!preserveTab) setLayout((current) => ({ ...current, centreTab: 'reel' }))
      try {
        setChat(await api.chatStatus(sourceId))
      } catch {
        /* chat is optional - the source simply has none */
      }
      try {
        const payload = await api.analysis(sourceId)
        setAnalysis(payload)
        const first = payload.candidates.find((clip) => clip.rank)
        setSelectedClipId(first?.id ?? null)
        if (first) {
          setPlayhead(first.start)
          setSeekRequest({ seconds: first.start, nonce: Date.now() })
        }
        try {
          setPeaks(await api.peaks(sourceId))
        } catch {
          /* peaks are optional */
        }
      } catch {
        /* not analyzed yet - the reel offers the analyze action */
      }
    },
    [setLayout],
  )

  const forgetSource = useCallback(
    async (source: SourceRow, fileDeleted: boolean, warnings: string[]) => {
      setRemoveTarget(null)
      if (source.id === selectedSourceId) {
        hydratedSourceRef.current = null
        setSelectedSourceId(null)
        setAnalysis(null)
        setPeaks(null)
        setSelectedClipId(null)
        setVerdicts({})
        setPlayhead(0)
        setChat(null)
        setCaptions(null)
        setJob(null)
      }
      await refreshSources()
      pushToast(
        'ok',
        fileDeleted
          ? `Removed “${source.name}” and deleted its file.`
          : `Removed “${source.name}”.`,
      )
      for (const warning of warnings) pushToast('info', warning)
    },
    [pushToast, refreshSources, selectedSourceId, setSelectedSourceId],
  )

  const confirmRelink = useCallback(
    async (updated: SourceInfo) => {
      setRelinkTarget(null)
      await refreshSources()
      pushToast('ok', `“${updated.name}” points at its file again.`)
    },
    [pushToast, refreshSources],
  )

  useEffect(() => {
    void probeEngine()
  }, [probeEngine])

  // A cold Electron launch can race the sidecar. Keep probing until it answers.
  useEffect(() => {
    if (engine !== 'offline') return
    const timer = window.setTimeout(() => void probeEngine(), 2500)
    return () => window.clearTimeout(timer)
  }, [engine, probeEngine])

  useEffect(() => {
    if (engine !== 'online') return
    void refreshSources()
    void refreshLearn()
  }, [engine, refreshSources, refreshLearn])

  // The install's own memory wins over this origin's localStorage. Somebody who
  // opened the shell yesterday and localhost today should get the same source,
  // because the two origins share a database and nothing else.
  const sessionApplied = useRef(false)
  useEffect(() => {
    if (engine !== 'online' || sessionApplied.current) return
    sessionApplied.current = true
    api
      .session()
      .then((stored) => {
        if (stored.source_id) setSelectedSourceId(stored.source_id)
      })
      .catch(() => {
        // Offline or a first launch: the localStorage value is still a fallback.
      })
  }, [engine, setSelectedSourceId])

  useEffect(() => {
    if (sources.length === 0) return
    const target =
      sources.find((source) => source.id === selectedSourceId) ??
      sources.find((source) => source.analyzed) ??
      sources[0]
    if (hydratedSourceRef.current === target.id) return
    void selectSource(target.id, true)
  }, [sources, selectedSourceId, selectSource])

  // Write the selection back so the next launch - from any origin - resumes.
  useEffect(() => {
    if (engine !== 'online' || !selectedSourceId) return
    void api.saveSession({ source_id: selectedSourceId }).catch(() => {
      /* remembering is best-effort; never surface this as a failure */
    })
  }, [engine, selectedSourceId])

  // Re-adopt a run that outlived the page. Without this a reload during a
  // ten-minute analysis left the work running with no progress shown, so the
  // only honest thing the UI could say was nothing.
  const adoptedJob = useRef(false)
  useEffect(() => {
    if (engine !== 'online' || adoptedJob.current) return
    adoptedJob.current = true
    void api
      .jobs()
      .then((running) => {
        const live = running.find((item) => item.status === 'running' || item.status === 'queued')
        if (live && !job) setJob(live)
      })
      .catch(() => {
        /* nothing to adopt */
      })
  }, [engine, job])

  // Clamp the persisted inspector width once, so a layout saved on a larger
  // display still opens as a working window on a smaller one.
  useEffect(() => {
    setLayout((current) => {
      const rightWidth = clamp(current.rightWidth, 340, 560)
      if (rightWidth === current.rightWidth) return current
      return { ...current, rightWidth }
    })
  }, [setLayout])

  useEffect(() => {
    const onResize = () => {
      setLayout((current) => {
        if (!current.inspectorFloating) return current
        const width = clamp(current.floatRect.width, 336, Math.max(336, window.innerWidth - 24))
        const height = clamp(current.floatRect.height, 380, Math.max(380, window.innerHeight - 60))
        const x = clamp(current.floatRect.x, 8, Math.max(8, window.innerWidth - width - 8))
        const y = clamp(current.floatRect.y, 36, Math.max(36, window.innerHeight - height - 8))
        if (
          width === current.floatRect.width &&
          height === current.floatRect.height &&
          x === current.floatRect.x &&
          y === current.floatRect.y
        ) {
          return current
        }
        return { ...current, floatRect: { x, y, width, height } }
      })
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [setLayout])

  useEffect(() => {
    if (compact) {
      setLayout((current) => {
        if (!panelStateBeforeCompact.current) {
          panelStateBeforeCompact.current = { rightOpen: current.rightOpen }
        }
        return current.rightOpen ? { ...current, rightOpen: false } : current
      })
      return
    }
    const saved = panelStateBeforeCompact.current
    if (!saved) return
    panelStateBeforeCompact.current = null
    setLayout((current) => ({ ...current, ...saved }))
  }, [compact, setLayout])

  const selectClip = useCallback(
    (clipId: string) => {
      setSelectedClipId(clipId)
      const clip = (analysis?.candidates ?? []).find((item) => item.id === clipId)
      if (!clip) return
      setPlayhead(clip.start)
      setSeekRequest({ seconds: clip.start, nonce: Date.now() })
    },
    [analysis],
  )

  const clips = useMemo<Clip[]>(
    () =>
      (analysis?.candidates ?? [])
        .filter((clip) => Boolean(clip.rank))
        .sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99)),
    [analysis],
  )

  const selectedClip = useMemo(
    () => clips.find((clip) => clip.id === selectedClipId) ?? null,
    [clips, selectedClipId],
  )

  const selectedSource = sources.find((source) => source.id === selectedSourceId) ?? null

  // Price the selected source before Analyze is pressed, and re-price when the
  // analysis state changes (a finished run leaves a warm transcript behind).
  useEffect(() => {
    const id = selectedSourceId
    setEstimate(null)
    if (!id) return
    let live = true
    api
      .sourceEstimate(id)
      .then((payload) => {
        if (live) setEstimate(payload.estimate)
      })
      .catch(() => {
        // The estimate is advisory; a failure just hides it.
        if (live) setEstimate(null)
      })
    return () => {
      live = false
    }
  }, [selectedSourceId, analysis])
  const fps = selectedSource?.fps || 30
  const duration = selectedSource?.duration ?? 0
  // Browsing uses the 720p copy when one exists; the API falls back to the master.
  const mediaSrc = selectedSourceId ? api.mediaUrl(selectedSourceId, true) : null
  const busy = Boolean(job && (job.status === 'running' || job.status === 'queued'))

  const cancelJob = async () => {
    if (!job) return
    try {
      setJob(await api.cancelJob(job.id))
    } catch (failure) {
      pushToast('error', (failure as Error).message)
    }
  }
  const labeling = busy || ingesting
  const shownPhases = job?.kind === 'chat' ? CHAT_PHASES : job?.kind === 'download' ? [{ id: 'download', label: 'Download', stages: ['download', 'ingest', 'fetch'] }] : PHASES
  const phases = phaseStates(job, shownPhases)

  // Open the work screen once per job, and only for work long enough that a
  // thin bar is not an answer. Hiding it does not reopen it on the next tick,
  // because the job id is what changed, not the progress.
  //
  // The "seen" marker is cleared whenever there is no job, so a new run always
  // opens the screen - including one that starts and finishes inside a single
  // poll, where a stale marker would otherwise swallow it.
  const seenJobRef = useRef<string | null>(null)
  useEffect(() => {
    if (!job) {
      seenJobRef.current = null
      setWorkOpen(false)
      return
    }
    if (seenJobRef.current !== job.id) {
      seenJobRef.current = job.id
      const long = job.kind === 'analyze' || job.kind === 'download' || job.kind === 'proxy'
      setWorkOpen(long && (job.status === 'running' || job.status === 'queued'))
    }
  }, [job])

  // Captions are shared by the inspector and the program monitor.
  useEffect(() => {
    let cancelled = false
    setCaptions(null)
    if (!selectedSourceId || !selectedClip) {
      setCaptionsLoading(false)
      return
    }
    setCaptionsLoading(true)
    api
      .captions(selectedSourceId, selectedClip.id)
      .then((payload) => {
        if (!cancelled) setCaptions(payload)
      })
      .catch(() => {
        if (!cancelled) setCaptions(null)
      })
      .finally(() => {
        if (!cancelled) setCaptionsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [selectedSourceId, selectedClip?.id, captionsNonce])

  // Job progress arrives as a stream; see watchJob for the polling fallback.
  useEffect(() => {
    if (!job || (job.status !== 'running' && job.status !== 'queued')) return
    const handle = (next: JobState) => {
      setJob(next)
      if (next.status === 'done') {
        if (next.kind === 'analyze' && next.analysis_ready) {
          // The job payload only carries counts now; fetch the reel shape once.
          const jobSource = next.source_id || jobSourceRef.current
          if (jobSource) {
            void (async () => {
              try {
                const payload = await api.analysis(jobSource)
                if (jobSource === selectedSourceId) {
                  setAnalysis(payload)
                  const first = payload.candidates.find((clip) => clip.rank)
                  setSelectedClipId(first?.id ?? null)
                  if (first) {
                    setPlayhead(first.start)
                    setSeekRequest({ seconds: first.start, nonce: Date.now() })
                  }
                  try {
                    setPeaks(await api.peaks(jobSource))
                  } catch {
                    /* peaks are optional */
                  }
                }
                pushToast('ok', firstCopy(payload))
              } catch (error) {
                pushToast('error', `Could not load the analysis: ${(error as Error).message}`)
              }
              void refreshSources()
            })()
          }
        }
        if (next.kind === 'chat' && selectedSourceId) {
          void api
            .chatStatus(selectedSourceId)
            .then((status) => setChat(status))
            .catch(() => {
              /* the fetch succeeded; a status refresh is best-effort */
            })
          pushToast('ok', 'Chat replay saved — re-analyze to score audience reaction')
        }
      }
      if (next.status === 'error') {
        // A download reports itself from startUrlIngest, which has the video's
        // name and, when Twitch withholds one, the advice that fixes it. Toasting
        // here too showed the same failure twice, the second time with the
        // exception class still glued to the front of the sentence.
        if (next.kind !== 'download') pushToast('error', next.error || 'Analysis failed')
      }
    }
    // Keyed on the job, not its status: a queued job that turns running must
    // keep its one stream instead of reconnecting on every state change.
    return watchJob(job.id, handle, 1000)
  }, [job?.id, selectedSourceId, refreshSources, pushToast])

  useEffect(() => {
    if (job?.status !== 'done') return
    const id = job.id
    const timer = window.setTimeout(() => {
      setJob((current) => (current?.id === id ? null : current))
    }, 4800)
    return () => window.clearTimeout(timer)
  }, [job?.id, job?.status])

  const runAnalyze = useCallback(
    async (force: boolean, sourceId?: string) => {
      const id = sourceId ?? selectedSourceId
      if (!id) return
      try {
        pushToast('info', force ? 'Re-analyzing…' : 'Analyzing…')
        jobSourceRef.current = id
        setLayout((current) => (current.flowMode ? { ...current, flowStep: 'analyze' } : current))
        setJob(await api.analyze(id, { limit: 10, force }))
      } catch (error) {
        pushToast('error', `Could not start analysis: ${(error as Error).message}`)
      }
    },
    [selectedSourceId, pushToast],
  )

  const fetchChat = useCallback(
    async (sourceId?: string) => {
      const id = sourceId ?? selectedSourceId
      if (!id) return
      try {
        pushToast('info', 'Fetching chat replay…')
        jobSourceRef.current = id
        setJob(await api.fetchChat(id))
      } catch (error) {
        pushToast('error', `Chat fetch failed: ${(error as Error).message}`)
      }
    },
    [selectedSourceId, pushToast],
  )

  const startUrlIngest = useCallback(
    async (url: string, choice?: UrlChoice) => {
      setUrlBusy(true)
      setIngesting(true)
      try {
        pushToast('info', 'Fetching that VOD…')
        const started = await api.ingestUrl(url, choice)
        jobSourceRef.current = null
        setJob(started)
        const finished = await pollUntilDone(started.id)
        if (finished.status === 'error') {
          // The job carries "FetchError: <what happened>"; the exception class is
          // noise in a toast, the sentence after it is the point.
          const reason = (finished.error || 'unknown error').replace(/^\w*Error:\s*/, '')
          pushToast('error', `Download failed: ${reason}`)
          return
        }
        const source = (finished as unknown as { analysis?: SourceInfo }).analysis
        await refreshSources()
        if (source?.id) await selectSource(source.id)
        setLayout((current) => (current.flowMode ? { ...current, flowStep: 'analyze' } : current))
        setIngestPath('')
        setUrlPreview(null)
        setJob(null)
        pushToast('ok', `Added ${source?.name ?? 'the video'}`)
      } catch (error) {
        pushToast('error', `Ingest failed: ${(error as Error).message}`)
      } finally {
        setIngesting(false)
        setUrlBusy(false)
      }
    },
    [pushToast, refreshSources, selectSource],
  )

  const handleIngest = useCallback(
    async (rawPath?: string) => {
      const path = (rawPath ?? ingestPath).trim()
      if (!path) return
      const isUrl = /^https?:\/\//i.test(path)
      setIngesting(true)
      try {
        if (isUrl) {
          // Show what the video is and which captions it already has, instead of
          // downloading first and discovering both afterwards.
          try {
            const preview = await api.previewSource(path)
            if (urlLanguages.length === 0) {
              try {
                setUrlLanguages(await api.languages())
              } catch {
                /* the sheet falls back to an empty picker */
              }
            }
            setUrlPreview(preview)
            setIngesting(false)
            return
          } catch (error) {
            // A long explanation (a gated VOD, say) belongs in the download's own
            // error, not pasted into a toast the download is about to repeat.
            const reason = (error as Error).message
            pushToast(
              'info',
              reason.length > 80
                ? 'Could not preview that URL - importing it directly.'
                : `Could not preview that URL (${reason}) - importing it directly.`,
            )
            await startUrlIngest(path)
            return
          }
        }
        setJob(null)
        const source = await api.ingest(path)
        await refreshSources()
        await selectSource(source.id)
        setLayout((current) => (current.flowMode ? { ...current, flowStep: 'analyze' } : current))
        setIngestPath('')
        pushToast('ok', `Ingested ${source.name}`)
      } catch (error) {
        pushToast('error', `Ingest failed: ${(error as Error).message}`)
      } finally {
        setIngesting(false)
      }
    },
    [ingestPath, refreshSources, selectSource, pushToast, startUrlIngest, urlLanguages.length],
  )


  const patchVerdicts = useCallback(
    (changes: Array<{ clipId: string; value: Verdict | undefined }>) => {
      setVerdicts((current) => {
        const next = { ...current }
        for (const change of changes) {
          if (change.value) next[change.clipId] = change.value
          else delete next[change.clipId]
        }
        return next
      })
    },
    [],
  )

  const handleVerdict = useCallback(
    async (clipId: string, verdict: Verdict, reason = '') => {
      if (!selectedSourceId) return
      if (verdict === 'reject' && reason === '') {
        setRejecting(clipId)
        return
      }
      setRejecting(null)
      const previous = verdicts[clipId]
      if (previous === verdict) return
      patchVerdicts([{ clipId, value: verdict === 'undo' ? undefined : verdict }])
      if (verdict === 'undo') {
        if (previous) {
          undoStackRef.current.push({ sourceId: selectedSourceId, clipId, prev: previous })
          redoStackRef.current = []
        }
        return
      }
      try {
        const result = await api.decide(selectedSourceId, clipId, verdict, reason)
        setLearn(result.state)
        undoStackRef.current.push({ sourceId: selectedSourceId, clipId, prev: previous })
        redoStackRef.current = []
      } catch (error) {
        patchVerdicts([{ clipId, value: previous }])
        pushToast('error', `Feedback not saved: ${(error as Error).message}`)
      }
    },
    [patchVerdicts, pushToast, selectedSourceId, verdicts],
  )

  const applyHistory = useCallback(
    (direction: 'undo' | 'redo') => {
      const from = direction === 'undo' ? undoStackRef.current : redoStackRef.current
      const to = direction === 'undo' ? redoStackRef.current : undoStackRef.current
      const entry = from.pop()
      if (!entry) return
      to.push({ ...entry, prev: verdicts[entry.clipId] })
      patchVerdicts([{ clipId: entry.clipId, value: entry.prev }])
    },
    [patchVerdicts, verdicts],
  )

  const handleBulk = useCallback(
    async (action: 'approve' | 'reject' | 'clear', clipIds: string[]) => {
      if (!selectedSourceId || !clipIds.length) return
      let changed = 0
      try {
        for (const clipId of clipIds) {
          const current = verdicts[clipId]
          if (action === 'clear' ? !current : current === action) continue
          undoStackRef.current.push({ sourceId: selectedSourceId, clipId, prev: current })
          patchVerdicts([{ clipId, value: action === 'clear' ? undefined : action }])
          if (action !== 'clear') {
            const result = await api.decide(
              selectedSourceId,
              clipId,
              action,
              action === 'reject' ? 'bulk' : '',
            )
            setLearn(result.state)
          }
          changed += 1
        }
        redoStackRef.current = []
        pushToast('ok', changed ? `${changed} ${changed === 1 ? 'clip' : 'clips'} updated.` : 'Nothing to change.')
      } catch (error) {
        pushToast('error', `The update stopped: ${(error as Error).message}`)
      }
    },
    [patchVerdicts, pushToast, selectedSourceId, verdicts],
  )

  const handleHookSaved = useCallback(
    (clipId: string, hook: string) => {
      setAnalysis((current) => {
        if (!current) return current
        return {
          ...current,
          candidates: current.candidates.map((clip) =>
            clip.id === clipId && clip.llm ? { ...clip, llm: { ...clip.llm, hook } } : clip,
          ),
        }
      })
      void refreshLearn()
    },
    [refreshLearn],
  )

  const handleClipUpdated = useCallback((updated: Clip) => {
    setAnalysis((current) => {
      if (!current) return current
      return {
        ...current,
        candidates: current.candidates.map((clip) => (clip.id === updated.id ? updated : clip)),
      }
    })
    // A trim changes the pages, and the selected clip keeps its id - so the
    // captions effect would otherwise keep showing the pre-trim words.
    setCaptionsNonce((value) => value + 1)
  }, [])

  const seekClip = useCallback((seconds: number) => {
    setSeekRequest({ seconds, nonce: Date.now() })
    setPlayhead(seconds)
  }, [])

  const openClip = useCallback(
    (clip: Clip) => {
      selectClip(clip.id)
      setLayout((current) => ({ ...current, centreTab: 'monitor' }))
    },
    [selectClip, setLayout],
  )

  const requestRender = useCallback(
    (target?: Clip | null) => {
      const clip = target ?? selectedClip
      if (!clip) {
        pushToast('info', 'Select a clip before rendering.')
        return
      }
      setSelectedClipId(clip.id)
      setLayout((current) =>
        current.flowMode
          ? { ...current, flowStep: 'render' as FlowStep }
          : { ...current, rightOpen: true, inspectorTab: 'output' },
      )
      setRenderRequest({ clipId: clip.id, nonce: Date.now() })
      pushToast('info', `Rendering clip ${clip.rank ? String(clip.rank).padStart(2, '0') : ''}…`)
    },
    [selectedClip, setLayout, pushToast],
  )

  // Finished renders stay on disk, so a reload still fills the Render and
  // Publish steps instead of asking for the same clip to be rendered again.
  useEffect(() => {
    if (!selectedSourceId || !analysis) return
    let live = true
    api
      .sourceRenders(selectedSourceId)
      .then((payload) => {
        if (!live) return
        setRenderedClips((current) => ({ ...payload.renders, ...current }))
      })
      .catch(() => {})
    return () => {
      live = false
    }
  }, [analysis, selectedSourceId])

  // ---- first-run tour -----------------------------------------------------

  const refreshReadiness = useCallback(async () => {
    try {
      setReadiness(await api.readiness())
      setReadinessError(null)
    } catch (error) {
      setReadinessError((error as Error).message)
    }
  }, [])

  // The readiness snapshot is only needed while someone is looking at it.
  useEffect(() => {
    if (tour.state.status !== 'running' && !setupOpen) return
    void refreshReadiness()
  }, [tour.state.status, tour.state.step, setupOpen, refreshReadiness])

  const tourProgress = useMemo(
    () => ({
      // A remembered selection can point at a source the library no longer
      // has (the list is app data, the selection is per browser). The add step
      // follows the live library instead, or it skips itself on an empty one.
      source: sources.length > 0,
      analysis: Boolean(analysis),
      clip: Boolean(selectedClip),
      verdict: Boolean(selectedClip && verdicts[selectedClip.id]),
      render: false,
    }),
    [sources.length, analysis, selectedClip, verdicts],
  )

  // A step that names a fact advances by itself once that fact is true, so the
  // tour follows the work instead of asking people to click "next" twice.
  useEffect(() => {
    if (tour.state.status !== 'running' || !tour.step.doneWhen) return
    if (!tourProgress[tour.step.doneWhen]) return
    const timer = window.setTimeout(() => tour.next(), 650)
    return () => window.clearTimeout(timer)
  }, [tour.state.status, tour.step.doneWhen, tourProgress, tour.next])

  const markTourSeen = useCallback(() => {
    if (tourSeenSent.current) return
    tourSeenSent.current = true
    setTourSeen(true)
    void api.setOnboarding(true).catch(() => {
      // Offline is not a reason to ask again in this profile; a later session
      // can retry when the sidecar answers.
      tourSeenSent.current = false
    })
  }, [])

  // Skipping or closing is a decision: it stops the automatic first-run card,
  // while Help -> Take the tour still replays it on request.
  const dismissTour = useCallback(() => {
    tour.close()
    markTourSeen()
  }, [tour.close, markTourSeen])

  useEffect(() => {
    if (engine !== 'online') return
    let live = true
    api
      .onboarding()
      .then((payload) => {
        if (!live) return
        setTourSeen((current) => (current === true ? true : payload.tour_seen))
      })
      .catch(() => {
        // An unreachable sidecar cannot remember anything; fall back to this
        // origin's own state so a fresh install still gets its tour.
        if (live) setTourSeen(false)
      })
    return () => {
      live = false
    }
  }, [engine])

  // Reaching the end by any route (button, arrow key, or finish) is the same
  // as skipping: the install has seen the tour.
  useEffect(() => {
    if (tour.state.status !== 'done' || tourSeen === true) return
    markTourSeen()
  }, [tour.state.status, tourSeen, markTourSeen])

  // A brand-new install with no sources gets the tour by itself, once.
  useEffect(() => {
    if (tour.state.status !== 'unseen' || startedEmpty !== true) return
    if (tourSeen !== false) return
    if (engine !== 'online' || sources.length > 0 || setupOpen) return
    // Showing it counts as seeing it: closing the window mid-card must not
    // make the next launch (or another origin) start over from step one.
    const timer = window.setTimeout(() => {
      tour.start()
      markTourSeen()
    }, 900)
    return () => window.clearTimeout(timer)
  }, [tour.state.status, tourSeen, engine, sources.length, setupOpen, startedEmpty, tour.start, markTourSeen])

  const onTourAction = useCallback(
    (action: TourActionId) => {
      switch (action) {
        case 'next':
          tour.next()
          return

        case 'analyze':
          void runAnalyze(false)
          return
        case 'select': {
          const first = clips[0]
          if (first) {
            selectClip(first.id)
            setLayout((current) => ({ ...current, rightOpen: true }))
          }
          tour.next()
          return
        }
        case 'approve':
          if (selectedClip) void handleVerdict(selectedClip.id, 'approve')
          return
        case 'render':
          requestRender()
          return
        case 'finish':
          tour.finish()
          return
      }
    },
    [
      tour.next,
      tour.finish,
      runAnalyze,
      clips,
      selectClip,
      setLayout,
      selectedClip,
      handleVerdict,
      requestRender,
    ],
  )

  const copyText = useCallback(
    async (text: string, label: string) => {
      if (!text) {
        pushToast('info', `Nothing to copy for ${label.toLowerCase()}.`)
        return
      }
      try {
        await navigator.clipboard.writeText(text)
        pushToast('ok', `${label} copied.`)
      } catch (error) {
        pushToast('error', `Could not copy: ${(error as Error).message}`)
      }
    },
    [pushToast],
  )

  const focusField = useCallback(
    (field: 'ingest' | 'source-search' | 'clip-search') => {
      if (field === 'clip-search') {
        setLayout((current) => ({
          ...current,
          area: 'clips',
          centreTab: 'reel',
          ...(current.flowMode ? { flowStep: 'review' as FlowStep } : null),
        }))
      } else {
        setLayout((current) => ({
          ...current,
          area: 'library',
          ...(current.flowMode ? { flowStep: 'source' as FlowStep } : null),
        }))
        window.dispatchEvent(new Event('clip-factory:focus-ingest'))
      }
      window.setTimeout(() => {
        const node = document.querySelector<HTMLInputElement>(`[data-field="${field}"]`)
        node?.scrollIntoView({ block: 'nearest' })
        node?.focus()
        node?.select()
      }, 110)
    },
    [setLayout],
  )

  const goStep = useCallback(
    (step: FlowStep) => {
      setLayout((current) => ({
        ...current,
        flowStep: step,
        // Review shows the inspector; the other steps keep the compact drawer shut.
        ...(step === 'review' ? { rightOpen: !compact } : null),
      }))
    },
    [compact, setLayout],
  )

  const goArea = useCallback(
    (area: Area) => {
      if (area === 'editor') {
        // The editor is a workspace surface; the guided flow has no step for it.
        setLayout((current) => ({ ...current, flowMode: false, area: 'editor' }))
        return
      }
      if (layout.flowMode) {
        goStep(stepForArea(area))
        return
      }
      setLayout((current) => ({
        ...current,
        area,
        ...(compact && area === 'clips' ? { rightOpen: false } : null),
      }))
    },
    [compact, goStep, layout.flowMode, setLayout],
  )

  const openInEditor = useCallback(
    (clipId?: string) => {
      if (clipId) selectClip(clipId)
      goArea('editor')
    },
    [goArea, selectClip],
  )

  // The tour crosses areas: ingest lives in the library, analysis and the
  // verdict live in clips. Move the room before the spotlight lands. In the
  // guided flow, map those anchors to the matching steps instead of forcing
  // the workspace, and leave the first two setup cards where they are.
  useEffect(() => {
    if (tour.state.status !== 'running') return
    if (tour.step.id === 'add') {
      if (layout.flowMode) goStep('source')
      else goArea('library')
      window.dispatchEvent(new Event('clip-factory:focus-ingest'))
      return
    }
    if (tour.step.id === 'welcome' || tour.step.id === 'ready') return
    if (tour.step.id === 'analyze') {
      if (layout.flowMode) goStep('analyze')
      else goArea('clips')
      return
    }
    goArea('clips')
  }, [tour.state.status, tour.step.id, goArea, goStep, layout.flowMode])

  const openSetup = useCallback(async () => {
    setSetupOpen(true)
    setHardwareError(null)
    try {
      setHardware(await api.hardware())
    } catch (error) {
      setHardwareError(`Hardware probe failed: ${(error as Error).message}`)
    }
  }, [])

  const exportBundle = useCallback(() => {
    if (!selectedSourceId) return
    const anchor = document.createElement('a')
    anchor.href = `/api/sources/${selectedSourceId}/export?format=bundle`
    anchor.download = ''
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    pushToast('info', 'Building the handoff bundle…')
  }, [selectedSourceId, pushToast])

  const counts = useMemo(
    () => ({
      all: clips.length,
      approved: clips.filter((clip) => verdicts[clip.id] === 'approve').length,
      rejected: clips.filter((clip) => verdicts[clip.id] === 'reject').length,
      pending: clips.filter((clip) => !verdicts[clip.id]).length,
    }),
    [clips, verdicts],
  )

  const visibleClips = useMemo(() => {
    const needle = layout.clipQuery?.toLowerCase() ?? ''
    return clips
      .filter((clip) => {
        if (layout.clipFilter === 'approved' && verdicts[clip.id] !== 'approve') return false
        if (layout.clipFilter === 'rejected' && verdicts[clip.id] !== 'reject') return false
        if (layout.clipFilter === 'pending' && verdicts[clip.id]) return false
        return true
      })
      .filter((clip) => {
        if (!needle.trim()) return true
        const haystack = `${clip.llm?.hook ?? ''} ${clip.text} ${clip.llm?.reason ?? ''}`.toLowerCase()
        return haystack.includes(needle.trim())
      })
      .sort((a, b) => {
        if (layout.clipSort === 'score') return b.final - a.final
        if (layout.clipSort === 'duration') return b.end - b.start - (a.end - a.start)
        return (a.rank ?? 99) - (b.rank ?? 99)
      })
  }, [clips, layout.clipFilter, layout.clipSort, layout.clipQuery, verdicts])

  const stepClip = useCallback(
    (direction: 1 | -1) => {
      if (!visibleClips.length) return
      const current = visibleClips.findIndex((clip) => clip.id === selectedClip?.id)
      const next =
        current === -1
          ? visibleClips[direction === 1 ? 0 : visibleClips.length - 1]
          : visibleClips[clamp(current + direction, 0, visibleClips.length - 1)]
      if (next) selectClip(next.id)
    },
    [visibleClips, selectedClip, selectClip],
  )

  const commands = useMemo<Record<string, AppCommand>>(() => {
    const list: AppCommand[] = [
      { id: 'file.import', label: 'Import source…', group: 'File', icon: 'upload', keywords: 'add ingest file path', run: () => focusField('ingest') },
      {
        id: 'file.fetchChat',
        label: 'Fetch chat replay',
        group: 'File',
        icon: 'activity',
        keywords: 'twitch messages audience',
        disabled: !selectedSourceId || !chat?.twitch_vod || chat.available || labeling,
        run: () => void fetchChat(),
      },
      {
        id: 'file.exportBundle',
        label: 'Export bundled project',
        group: 'File',
        icon: 'download',
        keywords: 'zip premiere resolve handoff',
        disabled: !selectedSourceId,
        run: exportBundle,
      },
      { id: 'file.setup', label: 'Hardware & models…', group: 'File', icon: 'sliders', keywords: 'setup gpu whisper', run: () => void openSetup() },

      { id: 'edit.searchSources', label: 'Search sources', group: 'Edit', icon: 'search', shortcut: 'Ctrl F', keywords: 'source filter', run: () => focusField('source-search') },
      { id: 'edit.searchClips', label: 'Search clips', group: 'Edit', icon: 'search', shortcut: 'Ctrl Shift F', keywords: 'reel filter', run: () => focusField('clip-search') },
      {
        id: 'edit.copyHook',
        label: 'Copy hook',
        group: 'Edit',
        icon: 'copy',
        disabled: !selectedClip?.llm?.hook,
        run: () => void copyText(selectedClip?.llm?.hook ?? '', 'Hook'),
      },
      {
        id: 'edit.copyTimecode',
        label: 'Copy timecode',
        group: 'Edit',
        icon: 'clock',
        disabled: !selectedClip,
        run: () =>
          void copyText(
            selectedClip
              ? `${formatTimecode(selectedClip.start, fps)} → ${formatTimecode(selectedClip.end, fps)}`
              : '',
            'Timecode',
          ),
      },
      {
        id: 'edit.copyTranscript',
        label: 'Copy transcript',
        group: 'Edit',
        icon: 'copy',
        disabled: !selectedClip?.text,
        run: () => void copyText(selectedClip?.text ?? '', 'Transcript'),
      },
      {
        id: 'edit.undo',
        label: 'Undo last verdict',
        group: 'Edit',
        icon: 'refresh',
        shortcut: 'Ctrl Z',
        disabled: undoStackRef.current.length === 0,
        run: () => applyHistory('undo'),
      },
      {
        id: 'edit.redo',
        label: 'Redo verdict',
        group: 'Edit',
        icon: 'refresh',
        shortcut: 'Ctrl Shift Z',
        disabled: redoStackRef.current.length === 0,
        run: () => applyHistory('redo'),
      },
      { id: 'edit.resetWorkspace', label: 'Reset layout', group: 'Edit', icon: 'refresh', danger: true, run: () => { setLayout({ ...DEFAULT_LAYOUT, floatRect: defaultFloatRect() }); pushToast('ok', 'Layout reset.') } },

      { id: 'view.library', label: 'Library', group: 'Go', icon: 'folder', shortcut: 'Ctrl 1', checked: layout.area === 'library', keywords: 'sources ingest bin area', run: () => goArea('library') },
      { id: 'view.clips', label: 'Clips', group: 'Go', icon: 'film', shortcut: 'Ctrl 2', checked: layout.area === 'clips', keywords: 'reel monitor timeline area', run: () => goArea('clips') },
      { id: 'view.editor', label: 'Editor', group: 'Go', icon: 'scissors', shortcut: 'Ctrl 4', checked: layout.area === 'editor', keywords: 'filmcraft timeline edit effects area', run: () => goArea('editor') },
      { id: 'view.publish', label: 'Publish', group: 'Go', icon: 'upload', shortcut: 'Ctrl 3', checked: layout.area === 'publish', keywords: 'uploads accounts performance area', run: () => goArea('publish') },

      { id: 'view.palette', label: 'Command palette', group: 'View', icon: 'command', shortcut: 'Ctrl K', run: () => setPaletteOpen(true) },
      { id: 'view.themes', label: 'Theme studio…', group: 'View', icon: 'palette', keywords: 'appearance color palette dark light marketplace studio', run: () => setThemesOpen(true) },
      { id: 'view.toggleInspector', label: 'Inspector', group: 'View', icon: 'panel-right', shortcut: 'Ctrl B', checked: layout.rightOpen, run: () => setLayout((current) => ({ ...current, rightOpen: !current.rightOpen })) },
      { id: 'view.floatInspector', label: 'Float inspector', group: 'View', icon: 'grip', checked: layout.inspectorFloating, disabled: !layout.rightOpen, run: () => setLayout((current) => ({ ...current, inspectorFloating: !current.inspectorFloating })) },
      { id: 'view.reel', label: 'Clips tab', group: 'View', icon: 'film', shortcut: '1', checked: layout.centreTab === 'reel', run: () => setLayout((current) => ({ ...current, centreTab: 'reel' })) },
      { id: 'view.monitor', label: 'Monitor tab', group: 'View', icon: 'monitor', shortcut: '2', checked: layout.centreTab === 'monitor', run: () => setLayout((current) => ({ ...current, centreTab: 'monitor' })) },
      { id: 'view.timeline', label: 'Timeline tab', group: 'View', icon: 'timeline', shortcut: '3', checked: layout.centreTab === 'timeline', run: () => setLayout((current) => ({ ...current, centreTab: 'timeline' })) },
      { id: 'view.inspectorProperties', label: 'Inspector — Properties', group: 'View', checked: layout.inspectorTab === 'properties', run: () => setLayout((current) => ({ ...current, rightOpen: true, inspectorTab: 'properties' })) },
      { id: 'view.inspectorCaptions', label: 'Inspector — Captions', group: 'View', checked: layout.inspectorTab === 'captions', run: () => setLayout((current) => ({ ...current, rightOpen: true, inspectorTab: 'captions' })) },
      { id: 'view.inspectorOutput', label: 'Inspector — Output', group: 'View', checked: layout.inspectorTab === 'output', run: () => setLayout((current) => ({ ...current, rightOpen: true, inspectorTab: 'output' })) },

      { id: 'clip.analyze', label: analysis ? 'Re-analyze source' : 'Analyze source', group: 'Clip', icon: 'sparkles', disabled: !selectedSourceId || labeling, run: () => void runAnalyze(Boolean(analysis)) },
      {
        id: 'clip.approve',
        label: selectedClip && verdicts[selectedClip.id] === 'approve' ? 'Undo approval' : 'Approve clip',
        group: 'Clip',
        icon: 'check',
        shortcut: 'A',
        checked: Boolean(selectedClip && verdicts[selectedClip.id] === 'approve'),
        disabled: !selectedClip,
        run: () => selectedClip && void handleVerdict(selectedClip.id, verdicts[selectedClip.id] === 'approve' ? 'undo' : 'approve'),
      },
      {
        id: 'clip.reject',
        label: selectedClip && verdicts[selectedClip.id] === 'reject' ? 'Undo rejection' : 'Reject clip',
        group: 'Clip',
        icon: 'x',
        shortcut: 'X',
        danger: true,
        checked: Boolean(selectedClip && verdicts[selectedClip.id] === 'reject'),
        disabled: !selectedClip,
        run: () => selectedClip && void handleVerdict(selectedClip.id, verdicts[selectedClip.id] === 'reject' ? 'undo' : 'reject'),
      },
      { id: 'clip.render', label: 'Render clip', group: 'Clip', icon: 'download', shortcut: 'R', disabled: !selectedClip, run: () => requestRender() },
      { id: 'clip.next', label: 'Next clip', group: 'Clip', icon: 'chevron-down', shortcut: 'J', disabled: visibleClips.length < 2, run: () => stepClip(1) },
      { id: 'clip.previous', label: 'Previous clip', group: 'Clip', icon: 'chevron-up', shortcut: 'K', disabled: visibleClips.length < 2, run: () => stepClip(-1) },

      { id: 'help.tour', label: 'Take the tour', group: 'Help', icon: 'sparkles', keywords: 'walkthrough guide onboarding first time', run: () => tour.start(true) },
      { id: 'help.shortcuts', label: 'Keyboard shortcuts', group: 'Help', icon: 'keyboard', shortcut: '?', run: () => setShortcutsOpen(true) },
      { id: 'help.setup', label: 'Hardware & models', group: 'Help', icon: 'sliders', run: () => void openSetup() },
      { id: 'help.about', label: 'About Clip Factory', group: 'Help', icon: 'info', run: () => setAboutOpen(true) },
    ]
    return Object.fromEntries(list.map((command) => [command.id, command]))
  }, [
    analysis,
    applyHistory,
    chat,
    copyText,
    exportBundle,
    fetchChat,
    focusField,
    fps,
    handleVerdict,
    labeling,
    layout.centreTab,
    layout.inspectorFloating,
    layout.inspectorTab,
    layout.area,
    layout.rightOpen,
    goArea,
    openSetup,
    pushToast,
    requestRender,
    runAnalyze,
    tour.start,
    selectedClip,
    selectedSourceId,
    setLayout,
    stepClip,
    verdicts,
    visibleClips.length,
  ])

  const openSourceMenu = useCallback(
    (source: SourceRow, position: { x: number; y: number }) => {
      const items: Array<AppCommand | null> = [
        {
          id: 'ctx.source.open',
          label: 'Open source',
          group: 'Source',
          run: () => void selectSource(source.id),
        },
        {
          id: 'ctx.source.analyze',
          label: source.analyzed ? 'Re-analyze source' : 'Analyze source',
          group: 'Source',
          disabled: labeling,
          run: () => {
            void (async () => {
              await selectSource(source.id)
              await runAnalyze(source.analyzed, source.id)
            })()
          },
        },
        source.id === selectedSourceId && chat?.twitch_vod && !chat.available
          ? {
              id: 'ctx.source.chat',
              label: 'Fetch chat replay',
              group: 'Source',
              disabled: labeling,
              run: () => void fetchChat(source.id),
            }
          : null,
        null,
        {
          id: 'ctx.source.copyPath',
          label: 'Copy source path',
          group: 'Source',
          run: () => void copyText(source.path, 'Source path'),
        },
        {
          id: 'ctx.source.copyMedia',
          label: 'Copy media URL',
          group: 'Source',
          run: () => void copyText(api.mediaUrl(source.id), 'Media URL'),
        },
        {
          id: 'ctx.source.reveal',
          label: 'Open preview in browser',
          group: 'Source',
          run: () => window.open(api.mediaUrl(source.id), '_blank', 'noopener,noreferrer'),
        },
        null,
        {
          id: 'ctx.source.relink',
          label: 'Relink file…',
          group: 'Source',
          run: () => setRelinkTarget(source),
        },
        {
          id: 'ctx.source.remove',
          label: 'Remove from library…',
          group: 'Source',
          danger: true,
          run: () => setRemoveTarget(source),
        },
      ]
      setContextMenu({ x: position.x, y: position.y, label: `${source.name} actions`, items })
    },
    [chat, copyText, fetchChat, labeling, runAnalyze, selectSource, selectedSourceId],
  )

  const openClipMenu = useCallback(
    (clip: Clip, position: { x: number; y: number }) => {
      const current = verdicts[clip.id]
      const items: Array<AppCommand | null> = [
        {
          id: 'ctx.clip.play',
          label: 'Open in monitor',
          group: 'Clip',
          run: () => openClip(clip),
        },
        null,
        {
          id: 'ctx.clip.approve',
          label: current === 'approve' ? 'Undo approval' : 'Approve clip',
          group: 'Clip',
          checked: current === 'approve',
          run: () => void handleVerdict(clip.id, current === 'approve' ? 'undo' : 'approve'),
        },
        {
          id: 'ctx.clip.reject',
          label: current === 'reject' ? 'Undo rejection' : 'Reject clip…',
          group: 'Clip',
          checked: current === 'reject',
          danger: true,
          run: () => void handleVerdict(clip.id, current === 'reject' ? 'undo' : 'reject'),
        },
        {
          id: 'ctx.clip.render',
          label: 'Render clip',
          group: 'Clip',
          run: () => requestRender(clip),
        },
        null,
        {
          id: 'ctx.clip.copyHook',
          label: 'Copy hook',
          group: 'Clip',
          disabled: !clip.llm?.hook,
          run: () => void copyText(clip.llm?.hook ?? '', 'Hook'),
        },
        {
          id: 'ctx.clip.copyTimecode',
          label: 'Copy timecode',
          group: 'Clip',
          run: () =>
            void copyText(
              `${formatTimecode(clip.start, fps)} → ${formatTimecode(clip.end, fps)}`,
              'Timecode',
            ),
        },
        {
          id: 'ctx.clip.copyTranscript',
          label: 'Copy transcript',
          group: 'Clip',
          run: () => void copyText(clip.text, 'Transcript'),
        },
      ]
      setContextMenu({ x: position.x, y: position.y, label: `Clip ${clip.rank ?? ''} actions`, items })
    },
    [copyText, fps, handleVerdict, openClip, requestRender, verdicts],
  )

  // Global keyboard map. Fields, modals and open menus own their own keys.
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      const inField = Boolean(target?.closest('input, textarea, select, [contenteditable="true"]'))
      const mod = event.ctrlKey || event.metaKey

      if (themesOpen) return

      if (mod && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setPaletteOpen((open) => !open)
        return
      }
      if (paletteOpen || shortcutsOpen || aboutOpen || setupOpen) return
    if (tour.state.status === 'running') return

      if (mod && ['1', '2', '3', '4'].includes(event.key)) {
        event.preventDefault()
        goArea(
          event.key === '1'
            ? 'library'
            : event.key === '2'
              ? 'clips'
              : event.key === '4'
                ? 'editor'
                : 'publish',
        )
        return
      }
      if (mod && !inField && event.key.toLowerCase() === 'z') {
        event.preventDefault()
        applyHistory(event.shiftKey ? 'redo' : 'undo')
        return
      }
      if (mod && !inField && event.key.toLowerCase() === 'y') {
        event.preventDefault()
        applyHistory('redo')
        return
      }
      if (mod && event.key.toLowerCase() === 'b') {
        event.preventDefault()
        setLayout((current) => ({ ...current, rightOpen: !current.rightOpen }))
        return
      }
      if (inField) return
      if (event.altKey) return
      if (event.repeat && !['j', 'k', 'ArrowDown', 'ArrowUp'].includes(event.key)) return

      if (event.key === 'Escape') {
        setRejecting(null)
        if (compact) setLayout((current) => ({ ...current, rightOpen: false }))
        return
      }
      if (event.key === '?' || (event.shiftKey && event.key === '/')) {
        event.preventDefault()
        setShortcutsOpen(true)
        return
      }
      if (event.key === '1') {
        setLayout((current) => ({ ...current, centreTab: 'reel' }))
        return
      }
      if (event.key === '2') {
        setLayout((current) => ({ ...current, centreTab: 'monitor' }))
        return
      }
      if (event.key === '3') {
        setLayout((current) => ({ ...current, centreTab: 'timeline' }))
        return
      }
      if (event.key === 'j' || event.key === 'ArrowDown') {
        event.preventDefault()
        stepClip(1)
        return
      }
      if (event.key === 'k' || event.key === 'ArrowUp') {
        event.preventDefault()
        stepClip(-1)
        return
      }
      if (!selectedClip) return
      if (event.key === 'a') {
        event.preventDefault()
        void handleVerdict(selectedClip.id, verdicts[selectedClip.id] === 'approve' ? 'undo' : 'approve')
        return
      }
      if (event.key === 'x') {
        event.preventDefault()
        void handleVerdict(selectedClip.id, verdicts[selectedClip.id] === 'reject' ? 'undo' : 'reject')
        return
      }
      if (event.key === 'r') {
        event.preventDefault()
        requestRender()
        return
      }
      if (event.key === 'l') {
        event.preventDefault()
        setLayout((current) => ({ ...current, monitorLoop: !current.monitorLoop }))
        return
      }
      if (event.code === 'Space') {
        event.preventDefault()
        if (layout.centreTab !== 'monitor') {
          setLayout((current) => ({ ...current, centreTab: 'monitor' }))
          window.setTimeout(() => monitorRef.current?.play(), 120)
        } else {
          monitorRef.current?.togglePlay()
        }
        return
      }
      if (layout.centreTab !== 'monitor') return
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault()
        monitorRef.current?.nudge((event.key === 'ArrowRight' ? 1 : -1) * (event.shiftKey ? 5 : 1))
        return
      }
      if (event.key === ',' || event.key === '.') {
        event.preventDefault()
        monitorRef.current?.step(event.key === '.' ? 1 : -1)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [
    aboutOpen,
    applyHistory,
    compact,
    goArea,
    handleVerdict,
    layout.centreTab,
    paletteOpen,
    requestRender,
    selectedClip,
    setLayout,
    setupOpen,
    shortcutsOpen,
    stepClip,
    themesOpen,
    verdicts,
  ])

  const closeContext = useCallback(() => setContextMenu(null), [])
  const onRunCommand = useCallback((command: AppCommand) => command.run(), [])

  // Review, Render and Publish each own the screen in the guided flow.
  const flowStep = layout.flowMode ? layout.flowStep : null
  const reviewWorkspace = flowStep === 'review'
  const renderWorkspace = flowStep === 'render'
  const publishWorkspace = flowStep === 'publish'
  const showRightDocked = !compact && !layout.inspectorFloating && (layout.rightOpen || reviewWorkspace)
  // In the guided flow the step owns the screen, so the rendered area follows
  // the step even if a saved workspace still carries an older area value.
  const activeArea: Area = layout.flowMode ? areaForStep(layout.flowStep) : layout.area

  // Guided-flow step state: a step is reachable when its inputs exist, and is
  // marked done when its outcome is on disk or in memory. Render is done once
  // the selected clip has a rendered file this session; Publish has no durable
  // per-run flag yet, so it stays unticked.
  const stepReady: Record<FlowStep, boolean> = {
    source: true,
    analyze: Boolean(selectedSourceId),
    review: Boolean(analysis),
    render: Boolean(selectedClip),
    publish: Boolean(selectedSourceId),
  }
  const stepDone: Record<FlowStep, boolean> = {
    // Source is only finished once Review is reachable, so a picked but
    // unanalyzed source never shows a tick beside a locked Review step.
    source: stepReady.review,
    analyze: Boolean(analysis),
    review: Object.keys(verdicts).length > 0,
    render: Boolean(selectedClip && renderedClips[selectedClip.id]),
    publish: false,
  }

  // The Analyze step shows the job itself. Elsewhere in the flow a job bar
  // shows only for a live or failed run; the full workspace keeps it always.
  const jobLive = job?.status === 'running' || job?.status === 'queued'
  const showJobBar =
    Boolean(job) &&
    !(layout.flowMode && (layout.flowStep === 'analyze' || (!jobLive && job?.status !== 'error')))

  const rejectingClip = clips.find((clip) => clip.id === rejecting) ?? null

  const timelineNode = (
    <Timeline
      clips={clips}
      selectedId={selectedClip?.id ?? null}
      peaks={peaks}
      duration={duration}
      fps={fps}
      verdicts={verdicts}
      hasSource={Boolean(selectedSourceId)}
      onSeek={seekClip}
      onSelect={selectClip}
      onOpenMonitor={() => setLayout((current) => ({ ...current, centreTab: 'monitor' }))}
      themeId={theme.activeTheme.id}
    />
  )

  const reelNode = (
    <Reel
      clips={visibleClips}
      counts={counts}
      sourceId={selectedSourceId}
      mediaSrc={mediaSrc ?? ''}
      selectedId={selectedClip?.id ?? null}
      verdicts={verdicts}
      filter={layout.clipFilter}
      sort={layout.clipSort}
      view={layout.flowMode ? 'list' : layout.clipView}
      showViewToggle={!layout.flowMode}
      query={layout.clipQuery ?? ''}
      hasSource={Boolean(selectedSourceId)}
      analysis={analysis}
      busy={labeling}
      onTour={() => tour.start(true)}
      onFilter={(filter) => setLayout((current) => ({ ...current, clipFilter: filter }))}
      onSort={(sort) => setLayout((current) => ({ ...current, clipSort: sort }))}
      onView={(view) => setLayout((current) => ({ ...current, clipView: view }))}
      onQuery={(query) => setLayout((current) => ({ ...current, clipQuery: query }))}
      onSelect={selectClip}
      onOpen={openClip}
      onVerdict={(clipId, verdict) => void handleVerdict(clipId, verdict)}
      onMenu={openClipMenu}
      onBulk={(action, clipIds) => void handleBulk(action, clipIds)}
      onAnalyze={() => void runAnalyze(Boolean(analysis))}
      onImport={() => focusField('ingest')}
    />
  )

  const monitorNode = (
    <Monitor
      ref={monitorRef}
      clip={selectedClip}
      mediaSrc={mediaSrc}
      sourceName={selectedSource?.name ?? 'No source'}
      sourceDuration={duration}
      fps={fps}
      captions={captions}
      captionsLoading={captionsLoading}
      seekRequest={seekRequest}
      overlay={layout.monitorOverlay}
      loop={layout.monitorLoop}
      guides={layout.monitorGuides}
      verdict={selectedClip ? verdicts[selectedClip.id] : undefined}
      onOverlay={(overlay) => setLayout((current) => ({ ...current, monitorOverlay: overlay }))}
      onLoop={(loop) => setLayout((current) => ({ ...current, monitorLoop: loop }))}
      onGuides={(guides) => setLayout((current) => ({ ...current, monitorGuides: guides }))}
      onTime={setPlayhead}
      onVerdict={(verdict) => {
        if (selectedClip) void handleVerdict(selectedClip.id, verdict)
      }}
      onOpenOutput={() => setLayout((current) => ({ ...current, rightOpen: true, inspectorTab: 'output' }))}
      onNotify={pushToast}
    />
  )

  // The monitor above the timeline, used by Review and the Clips monitor tab.
  const stageNode = (
    <div className="centre-split">
      {monitorNode}
      <div className="timeline-slot">{timelineNode}</div>
    </div>
  )

  const statusLabel = ingesting
    ? 'Ingesting'
    : busy
      ? job?.stage || 'Working'
      : job?.status === 'error'
        ? 'Job failed'
        : selectedSourceId
          ? 'Ready'
          : 'No source'
  // Elapsed against the pre-flight estimate, so a long run says where it is
  // rather than only what stage it reached. The estimate is absent for cached
  // analysis and for sources the sidecar could not price; then only elapsed.
  const jobElapsed = busy && job ? Math.max(0, job.elapsed || 0) : 0
  const jobTotal = busy ? (estimate?.seconds ?? 0) : 0
  const jobRemaining = jobTotal > 0 ? Math.max(0, jobTotal - jobElapsed) : 0
  // Past the estimate the run is simply slower than predicted; '0s left' would
  // read as though it were about to finish.
  const jobClock =
    jobTotal > 0
      ? jobRemaining > 5
        ? `${formatClock(jobRemaining)} left of ${formatClock(jobTotal)}`
        : 'longer than estimated'
      : null
  const elapsedLabel = busy && job
    ? [ `${formatClock(jobElapsed)} elapsed`, jobClock ].filter(Boolean).join(' · ')
    : null
  const statusDetail = ingesting
    ? 'reading the source'
    : busy
      ? [job?.detail || `${Math.round((job?.pct ?? 0) * 100)}%`, elapsedLabel]
          .filter(Boolean)
          .join('  ·  ')
      : job?.status === 'error'
        ? job?.error
        : undefined

  const inspectorProps = {
    sourceId: selectedSourceId ?? '',
    clip: selectedClip,
    captions,
    captionsLoading,
    verdict: selectedClip ? verdicts[selectedClip.id] : undefined,
    fps,
    tab: layout.inspectorTab,
    clipCount: clips.length,
    hasSource: Boolean(selectedSourceId),
    renderRequest,
    onTab: (tab: InspectorTab) => setLayout((current) => ({ ...current, inspectorTab: tab })),
    onVerdict: (verdict: Verdict) => {
      if (selectedClip) void handleVerdict(selectedClip.id, verdict)
    },
    onSeek: seekClip,
    onHookSaved: handleHookSaved,
    onClipUpdated: handleClipUpdated,
    onCaptions: (next: import('./types').Captions) => setCaptions(next),
    onNotify: pushToast,
  }

  // Grid columns for a centre pane plus, when docked, the resize grip and the
  // inspector.
  const railWidth = compact ? 272 : 320
  const paneColumns = `minmax(0, 1fr)${showRightDocked ? ` 5px ${layout.rightWidth}px` : ''}`

  // Review: rail, stage, inspector. Render: rail, stage, render pane (the stage
  // is dropped at compact widths). Publish: rail, publish pane.
  const reviewColumns = `${railWidth}px ${paneColumns}`
  const renderColumns = compact
    ? `${railWidth}px minmax(0, 1fr)`
    : `${railWidth}px minmax(0, 1fr) 380px`
  const publishColumns = `${railWidth}px minmax(0, 1fr)`

  // The inspector column is shared by the Clips area and the Review workspace:
  // the resize grip when docked, and the inspector slot itself.
  const inspectorColumn = (
    <>
      {showRightDocked ? (
        <Resizer
          side="right"
          value={layout.rightWidth}
          min={340}
          max={560}
          onChange={(value) => setLayout((current) => ({ ...current, rightWidth: value }))}
          onReset={() => setLayout((current) => ({ ...current, rightWidth: 400 }))}
          label="Resize inspector"
          controls="inspector"
        />
      ) : null}

      {!compact ? (
        <div
          className="inspector-slot"
          data-floating={layout.inspectorFloating ? 'true' : undefined}
          hidden={!layout.rightOpen && !reviewWorkspace}
        >
          <InspectorFrame
            floating={layout.inspectorFloating}
            rect={layout.floatRect}
            onRect={(rect) => setLayout((current) => ({ ...current, floatRect: rect }))}
            onDock={() => setLayout((current) => ({ ...current, inspectorFloating: false }))}
          >
            <Inspector
              {...inspectorProps}
              onFloat={
                layout.inspectorFloating
                  ? undefined
                  : () => setLayout((current) => ({ ...current, inspectorFloating: true }))
              }
            />
          </InspectorFrame>
        </div>
      ) : null}
    </>
  )

  // Compact widths open the inspector as a drawer; both headers share this.
  const inspectorToggle = compact ? (
    <IconButton
      icon="panel-right"
      size="sm"
      label="Inspector"
      active={layout.rightOpen}
      onClick={() => setLayout((current) => ({ ...current, rightOpen: !current.rightOpen }))}
    />
  ) : null

  // Render step pane: preset, framing, progress and the finished file. Finished
  // renders are kept for the Publish step.
  const renderPane = selectedClip && selectedSourceId ? (
    <div className="render-pane-scroll" data-tour="render">
      <RenderPanel
        sourceId={selectedSourceId}
        clipId={selectedClip.id}
        rank={selectedClip.rank}
        request={renderRequest}
        onNotify={pushToast}
        onRendered={(result) => {
          if (!result) return
          setRenderedClips((current) => ({ ...current, [selectedClip.id]: result }))
        }}
        onOpenEditor={openInEditor}
      />
    </div>
  ) : (
    <div className="render-pane-scroll">
      <p className="panel-note">Pick a clip in the list to render it.</p>
    </div>
  )

  if (engine !== 'online') {
    const failed = engine === 'offline'
    return (
      <main className="boot-screen">
        <div className="boot-card">
          <div className="boot-mark" aria-hidden="true">
            CF
          </div>
          <span className="boot-eyebrow">Clip Factory</span>
          <h1>{failed ? 'The local engine did not answer' : 'Starting the local engine'}</h1>
          <p>
            {failed
              ? 'The desktop sidecar runs on this machine. Nothing is uploaded and no account is needed.'
              : 'Warming up the cutter. This usually takes a second.'}
          </p>
          {failed ? (
            <>
              <code className="boot-detail">{engineError || 'No response from 127.0.0.1:8756'}</code>
              <div className="boot-actions">
                <button
                  type="button"
                  className="btn primary"
                  onClick={() => {
                    setEngine('checking')
                    void probeEngine()
                  }}
                >
                  Try again
                </button>
                <span className="boot-hint">
                  Running from source? Start the backend on port 8756, then retry.
                </span>
              </div>
            </>
          ) : (
            <div className="boot-progress" role="status" aria-label="Starting the local engine">
              <span className="boot-spinner" />
              <span className="boot-hint">Checking the sidecar on 127.0.0.1:8756</span>
            </div>
          )}
        </div>
      </main>
    )
  }

  return (
    <div className="app-shell" data-compact={compact ? 'true' : undefined}>
      <MenuBar
        menus={MENUS}
        commands={commands}
        onRun={onRunCommand}
        onOpenPalette={() => setPaletteOpen(true)}
        onOpenShortcuts={() => setShortcutsOpen(true)}
        modeToggle={{
          label: layout.flowMode ? 'Full workspace' : 'Guided flow',
          title: layout.flowMode
            ? 'Show the full Library, Clips and Publish workspace'
            : 'Return to the five-step guided flow',
          onClick: () =>
            setLayout((current) =>
              current.flowMode
                ? { ...current, flowMode: false, area: areaForStep(current.flowStep) }
                : { ...current, flowMode: true, flowStep: stepForArea(current.area) },
            ),
        }}
      />

      <div className="app-main" data-mode={layout.flowMode ? 'flow' : 'advanced'}>
        {layout.flowMode ? (
          <FlowBar
            step={layout.flowStep}
            ready={stepReady}
            done={stepDone}
            onStep={goStep}
            sources={sources}
            selectedId={selectedSourceId}
            onSelectSource={(source) => void selectSource(source.id)}
            onOpenLibrary={() => goStep('source')}
          />
        ) : (
          <Rail
            area={layout.area}
            onChange={goArea}
            actions={[
              { id: 'computer', label: 'This computer', icon: 'sliders', onSelect: () => void openSetup() },
              { id: 'themes', label: 'Theme studio', icon: 'palette', onSelect: () => setThemesOpen(true) },
              { id: 'shortcuts', label: 'Keyboard shortcuts', icon: 'keyboard', onSelect: () => setShortcutsOpen(true) },
              { id: 'about', label: 'About Clip Factory', icon: 'info', onSelect: () => setAboutOpen(true) },
            ]}
          />
        )}

        <div className="stage">

      {job && showJobBar ? (
        <div className="jobbar" data-status={job.status} role="status" aria-live="polite">
          <div className="job-phases">
            {shownPhases.map((phase) => (
              <span className="phase" key={phase.id} data-state={phases[phase.id] ?? 'idle'}>
                <span className="tick" />
                {phase.label}
              </span>
            ))}
          </div>
          <span className="job-detail">
            {job.status === 'error' ? job.error : `${job.detail || job.stage}`}
          </span>
          <span className="job-pct num">{Math.round(job.pct * 100)}%</span>
          {jobClock ? <span className="job-time num">{jobClock}</span> : null}
          {!workOpen && !layout.flowMode ? (
            <button type="button" className="btn sm ghost job-details" onClick={() => setWorkOpen(true)}>
              Details
            </button>
          ) : null}
          {job.status === 'queued' || job.status === 'running' ? (
            <button
              type="button"
              className="btn sm ghost job-cancel"
              disabled={job.cancelling}
              onClick={() => void cancelJob()}
            >
              {job.cancelling ? 'Cancelling…' : 'Cancel'}
            </button>
          ) : null}
          <IconButton icon="x" size="sm" label="Dismiss job status" onClick={() => setJob(null)} />
          <span className="job-track" aria-hidden="true">
            <i style={{ width: `${Math.round(job.pct * 100)}%` }} />
          </span>
        </div>
      ) : null}

      {job && workOpen && !layout.flowMode ? (
        <WorkScreen
          job={job}
          phases={shownPhases}
          phaseStates={phases}
          total={estimate?.seconds ?? null}
          onHide={() => setWorkOpen(false)}
          onCancel={() => void cancelJob()}
        />
      ) : null}

      {rejectingClip ? (
        <div className="reject-bar" role="group" aria-label="Choose a rejection reason">
          <span className="reject-lead">
            <Icon name="flag" size={13} />
            Reject clip {rejectingClip.rank ? String(rejectingClip.rank).padStart(2, '0') : ''} — why?
          </span>
          <div className="reject-reasons">
            {REJECT_REASONS.map((reason) => (
              <button
                type="button"
                className="reason-chip"
                key={reason}
                onClick={() => void handleVerdict(rejectingClip.id, 'reject', reason)}
              >
                {reason}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn sm ghost"
            onClick={() => void handleVerdict(rejectingClip.id, 'reject', 'unspecified')}
          >
            Skip
          </button>
          <IconButton icon="x" size="sm" label="Cancel rejection" onClick={() => setRejecting(null)} />
        </div>
      ) : null}

        {layout.flowMode && layout.flowStep === 'analyze' ? (
          <FlowAnalyze
            source={selectedSource}
            analysis={analysis}
            job={job && job.kind === 'analyze' ? job : null}
            phases={PHASES}
            phaseStates={phases}
            estimate={estimate}
            onAnalyze={() => void runAnalyze(Boolean(analysis))}
            onCancel={() => void cancelJob()}
            onReview={() => goStep('review')}
            onPickSource={() => goStep('source')}
            onOpenSetup={() => void openSetup()}
          />
        ) : (
          <>
        {activeArea === 'library' ? (
          <LibraryArea
            sources={sources}
            selectedId={selectedSourceId}
            analysis={analysis}
            busy={labeling}
            ingestPath={ingestPath}
            onSelect={(source) => void selectSource(source.id)}
            onIngestPath={setIngestPath}
            onIngest={() => void handleIngest()}
            onIngestFile={(path) => {
              // Browse and a dropped file both arrive here already resolved to a
              // real path, so they skip the URL-preview branch entirely.
              setIngestPath(path)
              void handleIngest(path)
            }}
            estimate={estimate}
            onAnalyze={() => void runAnalyze(Boolean(analysis))}
            onOpenClips={() => goArea('clips')}
            onSourceMenu={openSourceMenu}
            onRelinkSource={setRelinkTarget}
            onRemoveSource={setRemoveTarget}
            onOpenSetup={() => void openSetup()}
          />
        ) : null}

        {reviewWorkspace ? (
          <FlowReview
            source={selectedSource}
            clipCount={clips.length}
            busy={labeling}
            onFetchChat={
              selectedSourceId && chat?.twitch_vod && !chat.available ? () => void fetchChat() : undefined
            }
            onAnalyze={() => void runAnalyze(Boolean(analysis))}
            inspectorToggle={inspectorToggle}
            columns={reviewColumns}
            reel={reelNode}
            stage={stageNode}
            inspector={inspectorColumn}
          />
        ) : null}

        {renderWorkspace ? (
          <FlowRender
            source={selectedSource}
            clipCount={clips.length}
            columns={renderColumns}
            reel={reelNode}
            stage={compact ? undefined : stageNode}
            pane={renderPane}
          />
        ) : null}

        {publishWorkspace ? (
          <FlowPublish
            source={selectedSource}
            sourceId={selectedSourceId ?? ''}
            clips={clips}
            selectedClip={selectedClip}
            renderedClips={renderedClips}
            onSelectClip={selectClip}
            onGoRender={() => goStep('render')}
            onNotify={pushToast}
            onOpenEditor={openInEditor}
            onOpenWorkspacePublish={() => goArea('publish')}
            columns={publishColumns}
          />
        ) : null}

        {!layout.flowMode && activeArea === 'editor' ? (
          <Suspense fallback={<div className="panel-loading">Opening the editor…</div>}>
            <EditorArea
              renderedClips={renderedClips}
              clips={clips}
              selectedClipId={selectedClipId}
              onNotify={pushToast}
            />
          </Suspense>
        ) : null}

        {!layout.flowMode && activeArea === 'clips' ? (
          <section className="area area-clips" aria-label="Clips">
            <header className="area-head clips-head">
              <span className="area-eyebrow">Clips</span>
              <SourcePicker
                sources={sources}
                selectedId={selectedSourceId}
                onSelect={(source) => void selectSource(source.id)}
                onOpenLibrary={() => goArea('library')}
              />
              {selectedSource ? (
                <SourceMeta source={selectedSource} className="clips-head-meta" />
              ) : (
                <span className="clips-head-meta">Nothing loaded</span>
              )}
              <div className="area-actions">
                {selectedSourceId && chat?.twitch_vod && !chat.available ? (
                  <button type="button" className="btn sm ghost" disabled={labeling} onClick={() => void fetchChat()}>
                    <Icon name="activity" size={13} />
                    Fetch chat
                  </button>
                ) : null}
                <button
                  type="button"
                  className="btn sm primary analyze-button"
                  data-tour="analyze"
                  disabled={!selectedSourceId || labeling}
                  onClick={() => void runAnalyze(Boolean(analysis))}
                >
                  <Icon name="sparkles" size={13} />
                  {analysis ? 'Re-analyze' : 'Analyze'}
                </button>
                <Segmented
                  size="sm"
                  ariaLabel="Clip view"
                  value={layout.centreTab}
                  onChange={(value) => setLayout((current) => ({ ...current, centreTab: value as CentreTab }))}
                  options={[
                    { value: 'reel', label: 'Clips', count: clips.length || undefined },
                    { value: 'monitor', label: 'Monitor' },
                    { value: 'timeline', label: 'Timeline' },
                  ]}
                />
                {inspectorToggle}
              </div>
            </header>

            <div className="clips-body" style={{ gridTemplateColumns: paneColumns }}>
              <main className="area-centre" aria-label="Clip workspace">
                {layout.centreTab === 'reel' ? reelNode : layout.centreTab === 'monitor' ? stageNode : timelineNode}
              </main>
              {inspectorColumn}
            </div>
          </section>
        ) : null}


        {!layout.flowMode && activeArea === 'publish' ? (
          <PublishArea
            analysis={analysis}
            learn={learn}
            onRefreshLearn={refreshLearn}
            onNotify={pushToast}
            onOpenClips={() => goArea('clips')}
          />
        ) : null}
          </>
        )}

        {layout.flowMode ? (
          <FlowFooter step={layout.flowStep} ready={stepReady} onStep={goStep} />
        ) : null}
        </div>
      </div>

      {compact && layout.rightOpen ? (
        <>
          <button type="button" className="drawer-scrim" aria-label="Close inspector" onClick={() => setLayout((current) => ({ ...current, rightOpen: false }))} />
          <div className="drawer drawer-right" role="dialog" aria-modal="true" aria-label="Inspector">
            <Inspector {...inspectorProps} />
          </div>
        </>
      ) : null}

      <StatusBar
        busy={busy || ingesting}
        statusLabel={statusLabel}
        statusDetail={statusDetail}
        progress={job && (job.status === 'running' || job.status === 'queued') ? job.pct * 100 : null}
        sourceName={selectedSource?.name ?? null}
        duration={duration}
        clipLabel={selectedClip ? `Clip ${selectedClip.rank ? String(selectedClip.rank).padStart(2, '0') : '—'}` : null}
        asrBackend={analysis?.asr_backend || null}
        llmBackend={analysis?.llm_backend || null}
        chatMessages={chat?.available ? chat.messages : null}
        compact={compact}
        rightOpen={layout.rightOpen}
        onToggleRight={() => setLayout((current) => ({ ...current, rightOpen: !current.rightOpen }))}
        onOpenShortcuts={() => setShortcutsOpen(true)}
        themeName={theme.activeTheme.name}
        themeSwatch={theme.activeTheme.seeds.canvas}
        onOpenThemes={() => setThemesOpen(true)}
      />

      {contextMenu ? (
        <ContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          label={contextMenu.label}
          items={contextMenu.items}
          onRun={onRunCommand}
          onClose={closeContext}
        />
      ) : null}

      {tour.state.status === 'running' &&
      !paletteOpen &&
      !themesOpen &&
      !aboutOpen &&
      !shortcutsOpen &&
      !setupOpen ? (
        <TourOverlay
          step={tour.step}
          index={tour.index}
          total={tour.total}
          compact={compact}
          readiness={readiness}
          readinessError={readinessError}
          onRefresh={() => void refreshReadiness()}
          onOpenSetup={() => void openSetup()}
          onNext={tour.next}
          onBack={tour.back}
          onClose={dismissTour}
          onAction={onTourAction}
        />
      ) : null}

      {removeTarget ? (
        <RemoveDialog
          source={removeTarget}
          onClose={() => setRemoveTarget(null)}
          onRemoved={(fileDeleted, warnings) =>
            void forgetSource(removeTarget, fileDeleted, warnings)
          }
        />
      ) : null}

      {relinkTarget ? (
        <RelinkDialog
          source={relinkTarget}
          onClose={() => setRelinkTarget(null)}
          onRelinked={(updated) => void confirmRelink(updated)}
        />
      ) : null}

      {urlPreview ? (
        <UrlSheet
          preview={urlPreview}
          languages={urlLanguages}
          busy={urlBusy}
          onCancel={() => {
            if (!urlBusy) setUrlPreview(null)
          }}
          onConfirm={(choice) => void startUrlIngest(urlPreview.url, choice)}
        />
      ) : null}

      <CommandPalette
        open={paletteOpen}
        commands={Object.values(commands)}
        onRun={onRunCommand}
        onClose={() => setPaletteOpen(false)}
      />

      <Suspense fallback={null}>
        {themesOpen ? (
          <ThemeAtelier
            themes={theme.themes}
            activeId={theme.activeTheme.id}
            onClose={() => setThemesOpen(false)}
            onApply={theme.useThemeById}
            onSave={theme.saveCustom}
            onDelete={theme.deleteCustom}
            onToast={pushToast}
          />
        ) : null}

        {shortcutsOpen ? <ShortcutsDialog onClose={() => setShortcutsOpen(false)} /> : null}
        {aboutOpen ? (
          <AboutDialog
            version={version}
            onClose={() => setAboutOpen(false)}
            onOpenShortcuts={() => {
              setAboutOpen(false)
              setShortcutsOpen(true)
            }}
          />
        ) : null}
        {setupOpen ? (
          <SetupModal
            hardware={hardware}
            error={hardwareError}
            onClose={() => setSetupOpen(false)}
            onRefresh={() => void openSetup()}
          />
        ) : null}
      </Suspense>

      <div className="toast-stack" aria-live="polite">
        {toasts.map((toast) => (
          <div className="toast" key={toast.id} data-kind={toast.kind} role={toast.kind === 'error' ? 'alert' : 'status'}>
            <Icon name={toast.kind === 'error' ? 'alert' : toast.kind === 'ok' ? 'check' : 'info'} size={14} />
            <span>{toast.message}</span>
            <button
              type="button"
              className="toast-close"
              aria-label="Dismiss notification"
              onClick={() => setToasts((current) => current.filter((item) => item.id !== toast.id))}
            >
              <Icon name="x" size={12} />
            </button>
          </div>
        ))}
      </div>
    </div>
  )
}

function firstCopy(analysis: Analysis): string {
  const first = analysis.candidates.find((clip) => clip.rank)
  return first ? `${analysis.candidates.filter((clip) => clip.rank).length} clips ready` : 'Analysis finished with no clips'
}

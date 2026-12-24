import { useCallback, useEffect, useRef, useState } from 'react'
import { api, watchJob } from '../api'
import type { Clip, EditorProject, EditorStatus } from '../types'
import { Icon } from '../workspace/Icon'
import { Spinner } from '../workspace/ui'
import type { RenderResult } from './RenderPanel'

interface EditorAreaProps {
  renderedClips: Record<string, RenderResult>
  clips: Clip[]
  selectedClipId: string | null
  onNotify: (kind: 'ok' | 'error' | 'info', message: string) => void
}

interface PendingOpen {
  name: string
  bytes: ArrayBuffer
}

const EDITOR_SRC = '/editor/?host=parent'
const MAX_EDITOR_BYTES = 512 * 1024 * 1024
const MAX_EDITOR_NAME = 120

/** The editor iframe is same-origin (its parent bridge needs that); messages must match it exactly. */
function editorOrigin(): string {
  return new URL(EDITOR_SRC, window.location.href).origin
}

function isArrayBuffer(value: unknown): value is ArrayBuffer {
  return Object.prototype.toString.call(value) === '[object ArrayBuffer]'
}

function frameMatches(frame: HTMLIFrameElement | null): frame is HTMLIFrameElement {
  if (!frame?.contentWindow) return false
  return new URL(frame.src, window.location.href).origin === editorOrigin()
}

/** Strip folders, control characters and illegal characters from a name the editor sends. */
function safeFileName(raw: unknown, fallback: string): string {
  if (typeof raw !== 'string') return fallback
  const base = raw.split(/[\\/]/).pop() ?? ''
  const cleaned = base
    .replace(/[\u0000-\u001f\u007f<>:"|?*]/g, '')
    .replace(/^\.+/, '')
    .trim()
  return cleaned ? cleaned.slice(0, MAX_EDITOR_NAME) : fallback
}

function clipLabel(clip: Clip): string {
  return clip.llm?.title || clip.llm?.hook || clip.text
}

/**
 * FilmCraft runs in an iframe from the app's own loopback server. In host mode
 * (`?host=parent`) it receives rendered clips from this page and hands its
 * saves and exports back as downloads instead of writing to a folder it cannot
 * see.
 */
export function EditorArea({ renderedClips, clips, selectedClipId, onNotify }: EditorAreaProps) {
  const [status, setStatus] = useState<EditorStatus | null>(null)
  const [loadError, setLoadError] = useState('')
  const [installing, setInstalling] = useState<{ pct: number; detail: string } | null>(null)
  const [frameKey, setFrameKey] = useState(0)
  const [ready, setReady] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [failed, setFailed] = useState('')
  const [busyClip, setBusyClip] = useState(false)
  const [projects, setProjects] = useState<EditorProject[]>([])
  const [projectBusy, setProjectBusy] = useState(false)

  const renderedList = clips.filter((clip) => renderedClips[clip.id])
  const renderedIds = renderedList.map((clip) => clip.id).join(',')
  const [pick, setPick] = useState('')
  const frameRef = useRef<HTMLIFrameElement>(null)
  const pendingRef = useRef<PendingOpen | null>(null)

  const load = useCallback(() => {
    api
      .editorStatus()
      .then((next) => {
        setStatus(next)
        setLoadError('')
      })
      .catch((failure) => setLoadError((failure as Error).message))
  }, [])

  const loadProjects = useCallback(async () => {
    try {
      const result = await api.editorProjects()
      setProjects(result.projects)
    } catch {
      setProjects([])
    }
  }, [])

  useEffect(load, [load])
  useEffect(() => {
    void loadProjects()
  }, [loadProjects])

  useEffect(() => {
    const ids = renderedIds ? renderedIds.split(',') : []
    setPick((current) => {
      if (current && ids.includes(current)) return current
      if (selectedClipId && ids.includes(selectedClipId)) return selectedClipId
      return ids[0] ?? ''
    })
  }, [renderedIds, selectedClipId])

  const flushPending = useCallback(() => {
    const pending = pendingRef.current
    const frame = frameRef.current
    if (!pending || !frameMatches(frame)) return
    pendingRef.current = null
    frame.contentWindow!.postMessage(
      { type: 'filmcraft:open', name: pending.name, bytes: pending.bytes },
      editorOrigin(),
      [pending.bytes],
    )
  }, [])

  useEffect(() => {
    const onMessage = async (event: MessageEvent) => {
      const frame = frameRef.current
      // Only the editor frame, loaded from this page's own origin. Any other
      // window (a popup, this page itself, another frame) is ignored.
      if (!frameMatches(frame) || event.source !== frame.contentWindow) return
      if (event.origin !== editorOrigin()) return
      const data = event.data as Record<string, unknown> | null
      if (!data || typeof data !== 'object' || typeof data.type !== 'string') return
      if (data.type === 'filmcraft:ready') {
        setReady(true)
        setFailed('')
        flushPending()
      } else if (data.type === 'filmcraft:save') {
        const bytes = data.bytes
        if (!isArrayBuffer(bytes) || bytes.byteLength <= 0 || bytes.byteLength > MAX_EDITOR_BYTES) return
        const name = safeFileName(data.name, 'filmcraft-export')
        try {
          await api.saveEditorProject(name, bytes)
          await loadProjects()
          onNotify('ok', `Saved ${name} to FilmCraft projects.`)
        } catch (failure) {
          onNotify('error', (failure as Error).message)
        }
      } else if (data.type === 'filmcraft:dirty') {
        if (typeof data.dirty === 'boolean') setDirty(data.dirty)
      } else if (data.type === 'filmcraft:failed') {
        const text = typeof data.error === 'string' ? data.error.trim().slice(0, 300) : ''
        setFailed(text || 'The editor could not start.')
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [flushPending, onNotify])

  const install = async () => {
    setLoadError('')
    setInstalling({ pct: 0, detail: 'Starting download' })
    try {
      const job = await api.installEditor()
      watchJob(job.id, (next) => {
        if (next.status === 'running' || next.status === 'queued') {
          setInstalling({ pct: next.pct, detail: next.detail || next.stage || 'Downloading' })
        } else if (next.status === 'done') {
          setInstalling(null)
          onNotify('ok', 'FilmCraft editor installed.')
          load()
        } else {
          setInstalling(null)
          setLoadError(next.error || 'The editor download failed.')
        }
      })
    } catch (failure) {
      setInstalling(null)
      setLoadError((failure as Error).message)
    }
  }

  const remove = async () => {
    if (!window.confirm('Remove the FilmCraft editor? Sources and rendered clips stay.')) return
    try {
      setStatus(await api.removeEditor())
      setReady(false)
      setDirty(false)
      onNotify('info', 'FilmCraft editor removed.')
    } catch (failure) {
      setLoadError((failure as Error).message)
    }
  }

  const openInFrame = (name: string, bytes: ArrayBuffer) => {
    const frame = frameRef.current
    const safeName = safeFileName(name, 'clip.mp4')
    if (!ready || !frameMatches(frame)) {
      pendingRef.current = { name: safeName, bytes }
      onNotify('info', `Opening ${safeName} when the editor is ready…`)
      return
    }
    frame.contentWindow!.postMessage({ type: 'filmcraft:open', name: safeName, bytes }, editorOrigin(), [bytes])
  }

  const sendClip = async (clipId = pick) => {
    const result = renderedClips[clipId]
    if (!result) return
    setBusyClip(true)
    try {
      const response = await fetch(result.url)
      if (!response.ok) throw new Error(`Could not read the rendered file (${response.status}).`)
      const bytes = await response.arrayBuffer()
      if (bytes.byteLength > MAX_EDITOR_BYTES) throw new Error('The rendered file is larger than the editor accepts (512 MiB).')
      const name = safeFileName(result.filename, 'clip.mp4')
      openInFrame(name, bytes)
      onNotify('ok', `Sent ${name} to FilmCraft.`)
    } catch (failure) {
      onNotify('error', (failure as Error).message)
    } finally {
      setBusyClip(false)
    }
  }

  const reload = () => {
    setReady(false)
    setDirty(false)
    setFailed('')
    pendingRef.current = null
    setFrameKey((key) => key + 1)
  }

  const openProject = async (name: string) => {
    setProjectBusy(true)
    try {
      const response = await fetch(api.editorProjectUrl(name))
      if (!response.ok) throw new Error(`Could not open ${name}.`)
      const bytes = await response.arrayBuffer()
      openInFrame(name, bytes)
      onNotify('ok', `Opened ${name} in FilmCraft.`)
    } catch (failure) {
      onNotify('error', (failure as Error).message)
    } finally {
      setProjectBusy(false)
    }
  }

  const renameProject = async (name: string) => {
    const next = window.prompt('New project name', name)
    if (!next || next === name) return
    setProjectBusy(true)
    try {
      await api.renameEditorProject(name, next)
      await loadProjects()
      onNotify('ok', `Renamed to ${next}.`)
    } catch (failure) {
      onNotify('error', (failure as Error).message)
    } finally {
      setProjectBusy(false)
    }
  }

  const deleteProject = async (name: string) => {
    if (!window.confirm(`Delete project “${name}”?`)) return
    setProjectBusy(true)
    try {
      await api.deleteEditorProject(name)
      await loadProjects()
      onNotify('info', `Deleted ${name}.`)
    } catch (failure) {
      onNotify('error', (failure as Error).message)
    } finally {
      setProjectBusy(false)
    }
  }

  return (
    <section className="area area-editor" aria-label="Editor">
      <header className="area-head editor-head">
        <span className="area-eyebrow">Editor</span>
        <div className="area-title">
          <h1>FilmCraft</h1>
        </div>
        {status?.installed ? (
          <span className="pill ok">
            version {status.version}
            {dirty ? ' · unsaved changes' : ''}
          </span>
        ) : null}
        <span className="toolbar-spacer" />
        {status?.installed ? (
          <div className="area-actions editor-actions">
            <label className="select-wrap" title="Rendered clip to send to the editor">
              <Icon name="film" size={13} />
              <select
                value={pick}
                aria-label="Rendered clip"
                disabled={!renderedList.length || busyClip}
                onChange={(event) => setPick(event.target.value)}
              >
                {renderedList.length ? (
                  renderedList.map((clip) => (
                    <option key={clip.id} value={clip.id}>
                      Clip {clip.rank ?? '—'} · {clipLabel(clip).slice(0, 34)}
                    </option>
                  ))
                ) : (
                  <option value="">No rendered clips yet</option>
                )}
              </select>
              <Icon name="chevron-down" size={12} />
            </label>
            <button
              type="button"
              className="btn sm primary"
              disabled={!pick || busyClip}
              title={ready ? 'Import the rendered clip into FilmCraft' : 'Opens the editor and loads the clip'}
              onClick={() => void sendClip()}
            >
              <Icon name="scissors" size={13} />
              {busyClip ? 'Sending…' : 'Send clip'}
            </button>
            <button type="button" className="btn sm ghost" onClick={reload}>
              <Icon name="refresh" size={13} />
              Reload
            </button>
            <button type="button" className="btn sm ghost" onClick={() => void remove()}>
              <Icon name="trash" size={13} />
              Remove
            </button>
          </div>
        ) : null}
      </header>

      {loadError ? (
        <p className="warn-line editor-warn">
          <Icon name="alert" size={13} />
          {loadError}
        </p>
      ) : null}

      {!status ? (
        <div className="panel-loading">
          <Spinner label="Checking the editor" />
        </div>
      ) : !status.installed ? (
        <div className="editor-install">
          <span className="work-empty-mark" aria-hidden="true">
            <Icon name="scissors" size={22} />
          </span>
          <h2>Add an editing suite.</h2>
          <p>
            FilmCraft is an open-source video editor. It opens inside Clip Factory and runs on this
            machine. Send a rendered clip into it for multitrack edits, effects, titles and colour, then
            export or save back to your Downloads folder.
          </p>
          <p className="field-hint">
            One download, about {status.size_mb} MB · {status.license} license · version {status.available_version}
          </p>
          {installing ? (
            <div className="render-progress" role="status">
              <div className="meter" aria-hidden="true">
                <i style={{ width: `${Math.round(installing.pct * 100)}%` }} />
              </div>
              <div className="render-progress-meta">
                <span>
                  <Spinner label="" /> {installing.detail}
                </span>
                <span className="num">{Math.round(installing.pct * 100)}%</span>
              </div>
            </div>
          ) : (
            <div className="work-empty-actions">
              <button type="button" className="btn primary" onClick={() => void install()}>
                <Icon name="download" size={14} />
                Install FilmCraft
              </button>
              <a className="btn ghost" href={status.homepage} target="_blank" rel="noreferrer">
                <Icon name="external" size={13} />
                Project page
              </a>
            </div>
          )}
        </div>
      ) : (
        <div className="editor-stage">
          {failed ? (
            <div className="editor-failed" role="alert">
              <Icon name="alert" size={14} />
              <span>{failed}</span>
              <button type="button" className="btn sm ghost" onClick={reload}>
                Reload editor
              </button>
            </div>
          ) : null}
          {!ready && !failed ? (
            <div className="editor-loading">
              <Spinner label="Starting FilmCraft" />
            </div>
          ) : null}
          <iframe
            key={frameKey}
            ref={frameRef}
            className="editor-frame"
            src={EDITOR_SRC}
            title="FilmCraft video editor"
            sandbox="allow-scripts allow-same-origin allow-downloads"
            allow="fullscreen; clipboard-read; clipboard-write"
            referrerPolicy="no-referrer"
            allowFullScreen
          />
          <section className="editor-projects">
            <header className="editor-projects-head">
              <span className="label">FilmCraft projects</span>
              <button type="button" className="btn sm ghost" onClick={() => void loadProjects()} disabled={projectBusy}>
                <Icon name="refresh" size={12} />
                Refresh
              </button>
            </header>
            {projects.length ? (
              <ul className="editor-project-list">
                {projects.map((project) => (
                  <li key={project.name}>
                    <span className="editor-project-name">{project.name}</span>
                    <span className="num editor-project-size">{Math.round(project.bytes / 1024)} KB</span>
                    <div className="editor-project-actions">
                      <button type="button" className="btn sm" disabled={projectBusy} onClick={() => void openProject(project.name)}>
                        Open
                      </button>
                      <button type="button" className="btn sm ghost" disabled={projectBusy} onClick={() => void renameProject(project.name)}>
                        Rename
                      </button>
                      <button type="button" className="btn sm ghost" disabled={projectBusy} onClick={() => void deleteProject(project.name)}>
                        Delete
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="field-hint">No saved projects yet. Save from FilmCraft to store one here.</p>
            )}
          </section>
          <footer className="editor-foot">
            <span className="field-hint">
              Rendered clips arrive from the button above. Save in FilmCraft stores the project here; Open loads it back.
            </span>
            <span className="field-hint">Runs on this machine · nothing is uploaded.</span>
          </footer>
        </div>
      )}
    </section>
  )
}

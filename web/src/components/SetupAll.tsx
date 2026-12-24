import { useCallback, useEffect, useRef, useState } from 'react'
import { api, watchJob } from '../api'
import type { EditorStatus, ModelsPayload, ToolsPayload } from '../types'
import { Icon } from '../workspace/Icon'
import { Spinner } from '../workspace/ui'

interface Item {
  id: string
  label: string
  status: 'pending' | 'running' | 'done' | 'error'
  detail?: string
  error?: string
}

export function SetupAll({ onRefresh }: { onRefresh: () => void }) {
  const [items, setItems] = useState<Item[]>([])
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const timers = useRef<Array<() => void>>([])

  const buildChecklist = useCallback(async () => {
    setLoading(true)
    try {
      const [tools, models, editor] = await Promise.all([
        api.tools(),
        api.models(),
        api.editorStatus(),
      ])
      const next: Item[] = []
      for (const tool of (tools as ToolsPayload).tools) {
        if (!tool.installed) next.push({ id: `tool:${tool.id}`, label: tool.label, status: 'pending' })
      }
      const modelsPayload = models as ModelsPayload
      const asrId = modelsPayload.recommended.asr
      const asr = asrId ? modelsPayload.models.find((model) => model.id === asrId) : null
      if (asr && !asr.installed) {
        next.push({ id: `model:${asr.id}`, label: `Speech model: ${asr.label}`, status: 'pending' })
      }
      const llmId = modelsPayload.recommended.llm
      const llm = llmId ? modelsPayload.models.find((model) => model.id === llmId) : null
      if (llm && !llm.installed) {
        next.push({ id: `model:${llm.id}`, label: `Scoring model: ${llm.label}`, status: 'pending' })
      }
      if (!(editor as EditorStatus).installed) {
        next.push({ id: 'editor', label: 'FilmCraft editor', status: 'pending' })
      }
      setItems(next)
    } catch {
      setItems([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void buildChecklist()
    return () => {
      timers.current.forEach((stop) => stop())
      timers.current = []
    }
  }, [buildChecklist])

  const watchUntilDone = (jobId: string, onProgress: (detail: string) => void) =>
    new Promise<void>((resolve, reject) => {
      let settled = false
      const stop = watchJob(
        jobId,
        (job) => {
          onProgress(job.detail || job.stage)
          if (settled) return
          if (job.status === 'done') {
            settled = true
            stop()
            resolve()
          } else if (job.status === 'error' || job.status === 'cancelled') {
            settled = true
            stop()
            reject(new Error(job.error || 'install failed'))
          }
        },
        700,
      )
      timers.current.push(stop)
    })

  const runAll = async () => {
    if (running || items.length === 0) return
    setRunning(true)
    const queue = [...items]
    for (const item of queue) {
      setItems((current) =>
        current.map((entry) =>
          entry.id === item.id ? { ...entry, status: 'running', detail: 'starting', error: undefined } : entry,
        ),
      )
      try {
        if (item.id.startsWith('tool:')) {
          const toolId = item.id.slice('tool:'.length)
          const job = await api.installTool(toolId)
          await watchUntilDone(job.id, (detail) => {
            setItems((current) =>
              current.map((entry) => (entry.id === item.id ? { ...entry, detail } : entry)),
            )
          })
        } else if (item.id.startsWith('model:')) {
          const modelId = item.id.slice('model:'.length)
          const job = await api.downloadModel(modelId)
          await watchUntilDone(job.id, (detail) => {
            setItems((current) =>
              current.map((entry) => (entry.id === item.id ? { ...entry, detail } : entry)),
            )
          })
          await api.activateModel(modelId)
        } else if (item.id === 'editor') {
          const job = await api.installEditor()
          await watchUntilDone(job.id, (detail) => {
            setItems((current) =>
              current.map((entry) => (entry.id === item.id ? { ...entry, detail } : entry)),
            )
          })
        }
        // Clear the item as soon as it finishes.
        setItems((current) => current.filter((entry) => entry.id !== item.id))
      } catch (failure) {
        setItems((current) =>
          current.map((entry) =>
            entry.id === item.id
              ? { ...entry, status: 'error', error: (failure as Error).message }
              : entry,
          ),
        )
      }
    }
    setRunning(false)
    await buildChecklist()
    onRefresh()
  }

  if (loading) {
    return (
      <div className="panel-loading">
        <Spinner label="Checking what is missing" />
      </div>
    )
  }

  if (items.length === 0) {
    return (
      <p className="field-hint">
        <Icon name="check" size={13} /> Everything needed is already installed.
      </p>
    )
  }

  return (
    <div className="setup-all">
      <ul className="setup-checklist">
        {items.map((item) => (
          <li key={item.id} className={`setup-check-item status-${item.status}`}>
            <span className="setup-check-mark" aria-hidden="true">
              {item.status === 'done' ? (
                <Icon name="check" size={13} />
              ) : item.status === 'running' ? (
                <Spinner label="" />
              ) : item.status === 'error' ? (
                <Icon name="alert" size={13} />
              ) : (
                <span aria-hidden="true">○</span>
              )}
            </span>
            <span className="setup-check-label">{item.label}</span>
            {item.status === 'running' && item.detail ? (
              <span className="num setup-check-detail">{item.detail}</span>
            ) : null}
            {item.error ? <span className="warn-line">{item.error}</span> : null}
          </li>
        ))}
      </ul>
      <button
        type="button"
        className="btn"
        disabled={running}
        onClick={() => void runAll()}
      >
        <Icon name="download" size={14} />
        {running ? 'Setting up…' : 'Set up everything'}
      </button>
    </div>
  )
}
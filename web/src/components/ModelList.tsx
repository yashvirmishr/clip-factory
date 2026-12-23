import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { api, formatBytes, watchJob } from '../api'
import type { ModelsPayload, ModelStatus, ModelVerify } from '../types'
import { Icon } from '../workspace/Icon'
import { IconButton, Spinner } from '../workspace/ui'

const KIND_LABEL: Record<string, string> = {
  asr: 'Transcription',
  vad: 'Voice activity',
  llm: 'Scoring',
  face: 'Framing',
}

const KIND_HINT: Record<string, string> = {
  asr: 'Turns speech into caption timings.',
  vad: 'Cuts silence before transcription runs.',
  llm: 'Re-ranks hooks and titles; optional.',
  face: 'Tracks the speaker for auto framing.',
}

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'asr', label: 'Speech' },
  { id: 'vad', label: 'Speech detection' },
  { id: 'llm', label: 'Scoring' },
  { id: 'face', label: 'Framing' },
]

const CHECK_LABEL: Record<string, string> = {
  file: 'File',
  header: 'Format',
  checksum: 'Checksum',
  load: 'Load test',
}

// Only these kinds have an "active model" setting; a face model is picked up by
// path, so offering "Use model" on it would be a button that cannot work.
const ACTIVATABLE = new Set(['asr', 'vad', 'llm'])

interface RowState {
  jobId?: string
  pct: number
  detail: string
  error?: string
  verifying?: boolean
  verify?: ModelVerify
  verifyError?: string
}

interface AddForm {
  label: string
  kind: string
  url: string
  filename: string
  size_gb: string
  sha256: string
}

const EMPTY_FORM: AddForm = { label: '', kind: 'asr', url: '', filename: '', size_gb: '', sha256: '' }

function filenameFromUrl(url: string): string {
  try {
    const name = decodeURIComponent(new URL(url).pathname.split('/').pop() ?? '')
    return /^[\w.\-]+$/.test(name) ? name : ''
  } catch {
    return ''
  }
}

/**
 * The model shelf: what is installed, what is worth installing, and how to add
 * something the manifest has never heard of.
 *
 * "Check" is the important button. A file name in a list is not evidence that
 * the bytes are complete, that the format matches the kind, or that whisper can
 * load it. The checks are shown one by one rather than collapsed into a green
 * tick, because the difference between "header looks right" and "it loaded" is
 * exactly what people need when a model misbehaves.
 */
export function ModelList() {
  const [payload, setPayload] = useState<ModelsPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [rows, setRows] = useState<Record<string, RowState>>({})
  const [kind, setKind] = useState('all')
  const [query, setQuery] = useState('')
  const [addOpen, setAddOpen] = useState(false)
  const [form, setForm] = useState<AddForm>(EMPTY_FORM)
  const [addError, setAddError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [checkingAll, setCheckingAll] = useState(false)
  const timers = useRef<Array<() => void>>([])

  const load = useCallback(async () => {
    try {
      setPayload(await api.models())
      setError(null)
    } catch (failure) {
      setError((failure as Error).message)
    }
  }, [])

  useEffect(() => {
    void load()
    return () => {
      timers.current.forEach((stop) => stop())
      timers.current = []
    }
  }, [load])

  const patch = (id: string, next: Partial<RowState>) =>
    setRows((current) => ({ ...current, [id]: { ...(current[id] ?? { pct: 0, detail: '' }), ...next } }))

  const watch = (modelId: string, jobId: string) => {
    const stop = watchJob(
      jobId,
      (job) => {
        patch(modelId, { pct: job.pct, detail: job.detail || job.stage })
        if (job.status === 'done') {
          setRows((current) => {
            const next = { ...current }
            delete next[modelId]
            return next
          })
          void load()
        } else if (job.status === 'error' || job.status === 'cancelled') {
          patch(modelId, { error: job.error || 'download failed', pct: 0 })
        }
      },
      600,
    )
    timers.current.push(stop)
  }

  const download = async (model: ModelStatus) => {
    patch(model.id, { pct: 0, detail: 'starting', error: undefined, verify: undefined })
    try {
      const job = await api.downloadModel(model.id)
      patch(model.id, { jobId: job.id })
      watch(model.id, job.id)
    } catch (failure) {
      patch(model.id, { error: (failure as Error).message })
    }
  }

  const activate = async (model: ModelStatus) => {
    try {
      const result = await api.activateModel(model.id)
      if (result.warning) setError(result.warning)
      await load()
    } catch (failure) {
      setError((failure as Error).message)
    }
  }

  const verifyOne = async (model: ModelStatus) => {
    patch(model.id, { verifying: true, verifyError: undefined, error: undefined })
    try {
      const report = await api.verifyModel(model.id)
      patch(model.id, { verifying: false, verify: report })
      return report
    } catch (failure) {
      patch(model.id, { verifying: false, verifyError: (failure as Error).message })
      return null
    }
  }

  const verifyInstalled = async () => {
    if (!payload) return
    const installed = payload.models.filter((model) => model.installed)
    setCheckingAll(true)
    for (const model of installed) {
      await verifyOne(model)
    }
    setCheckingAll(false)
  }

  const remove = async (model: ModelStatus) => {
    if (!window.confirm(`Remove "${model.label}" and its downloaded file?`)) return
    try {
      const next = await api.removeModel(model.id)
      setPayload(next)
      setError(null)
    } catch (failure) {
      setError((failure as Error).message)
    }
  }

  const submitAdd = async (event: FormEvent) => {
    event.preventDefault()
    setAddError(null)
    setAdding(true)
    try {
      const next = await api.addModel({
        label: form.label.trim(),
        kind: form.kind,
        url: form.url.trim(),
        // The URL blur usually fills this, but a paste-and-submit should not
        // dead-end on a field the user never had to touch.
        filename: form.filename.trim() || filenameFromUrl(form.url),
        size_gb: Number(form.size_gb) || 0,
        sha256: form.sha256.trim(),
      })
      setPayload(next)
      setForm(EMPTY_FORM)
      setAddOpen(false)
      setKind('all')
    } catch (failure) {
      setAddError((failure as Error).message)
    } finally {
      setAdding(false)
    }
  }

  const models = useMemo(() => {
    if (!payload) return []
    const recommended = new Set(
      [payload.recommended.asr, payload.recommended.llm].filter(Boolean) as string[],
    )
    const needle = query.trim().toLowerCase()
    const order: Record<string, number> = { asr: 0, vad: 1, llm: 2, face: 3 }
    return [...payload.models]
      .sort(
        (a, b) =>
          (order[a.kind] ?? 9) - (order[b.kind] ?? 9) ||
          Number(b.active) - Number(a.active) ||
          Number(recommended.has(b.id)) - Number(recommended.has(a.id)) ||
          Number(b.installed) - Number(a.installed) ||
          a.size_gb - b.size_gb,
      )
      .filter((model) => kind === 'all' || model.kind === kind)
      .filter(
        (model) =>
          !needle ||
          `${model.label} ${model.filename} ${model.speed}`.toLowerCase().includes(needle),
      )
  }, [payload, kind, query])

  if (!payload) {
    return (
      <div className="panel-loading">
        <Spinner label={error ?? 'Reading model manifest'} />
      </div>
    )
  }

  const recommended = new Set(
    [payload.recommended.asr, payload.recommended.llm].filter(Boolean) as string[],
  )
  const installed = payload.models.filter((model) => model.installed)
  const activeAsr = payload.models.find((model) => model.active && model.kind === 'asr')
  const countFor = (id: string) =>
    id === 'all' ? payload.total_count : payload.models.filter((model) => model.kind === id).length

  return (
    <div className="model-page">
      <div className="model-summary" aria-label="Model summary">
        <div className="model-stat">
          <b className="num">{payload.installed_count}</b>
          <span>installed</span>
        </div>
        <div className="model-stat">
          <b className="num">{formatBytes(payload.disk_used_gb * 1e9)}</b>
          <span>on disk</span>
        </div>
        <div className="model-stat">
          <b className="num">{payload.available_gb.toFixed(1)} GB</b>
          <span>free memory</span>
        </div>
        <div className="model-stat model-stat-wide">
          <b>{activeAsr ? activeAsr.label.replace(/\(.*$/, '') : 'No speech model'}</b>
          <span>{activeAsr ? 'listening with this' : 'transcription uses the stand-in'}</span>
        </div>
      </div>

      <div className="model-toolbar">
        <div className="model-filters" role="group" aria-label="Filter models by kind">
          {FILTERS.map((filter) => (
            <button
              type="button"
              key={filter.id}
              className="chip"
              data-on={kind === filter.id}
              aria-pressed={kind === filter.id}
              onClick={() => setKind(filter.id)}
            >
              {filter.label}
              <span className="num"> {countFor(filter.id)}</span>
            </button>
          ))}
        </div>
        <label className="model-search">
          <Icon name="search" size={13} />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find a model"
            aria-label="Find a model"
          />
          {query ? (
            <button type="button" className="model-search-clear" onClick={() => setQuery('')} aria-label="Clear search">
              <Icon name="x" size={11} />
            </button>
          ) : null}
        </label>
        <div className="model-tools">
          <button
            type="button"
            className="btn sm ghost"
            onClick={() => void verifyInstalled()}
            disabled={checkingAll || installed.length === 0}
          >
            <Icon name={checkingAll ? 'refresh' : 'check'} size={13} />
            {checkingAll ? 'Checking…' : 'Check installed'}
          </button>
          <button
            type="button"
            className={`btn sm ${addOpen ? '' : 'ghost'}`}
            aria-expanded={addOpen}
            onClick={() => {
              setAddOpen((open) => !open)
              setAddError(null)
            }}
          >
            <Icon name={addOpen ? 'x' : 'plus'} size={13} />
            {addOpen ? 'Close' : 'Add model'}
          </button>
        </div>
      </div>

      {payload.whisper_cli ? (
        <p className="model-path">
          whisper.cpp <code>{payload.whisper_cli}</code>
        </p>
      ) : (
        <div className="model-warning">
          <Icon name="alert" size={14} />
          <div className="model-warning-copy">
            <p>
              whisper.cpp is not installed. Add <code>whisper-cli.exe</code> to the app&apos;s{' '}
              <code>bin</code> folder or your <code>PATH</code>; transcription uses the deterministic
              stub until then.
            </p>
          </div>
        </div>
      )}

      {addOpen ? (
        <form className="model-add-form" onSubmit={(event) => void submitAdd(event)}>
          <header className="model-add-head">
            <div>
              <span className="label">Custom</span>
              <h4>Add a model by download URL</h4>
            </div>
            <span className="field-hint">GGUF, ggml or ONNX</span>
          </header>
          <div className="model-form-grid">
            <label className="model-field model-field-wide">
              <span>Name</span>
              <input
                value={form.label}
                onChange={(event) => setForm({ ...form, label: event.target.value })}
                placeholder="My speech model"
                required
                maxLength={80}
              />
            </label>
            <label className="model-field">
              <span>Kind</span>
              <select
                value={form.kind}
                onChange={(event) => setForm({ ...form, kind: event.target.value })}
              >
                {FILTERS.filter((filter) => filter.id !== 'all').map((filter) => (
                  <option key={filter.id} value={filter.id}>
                    {KIND_LABEL[filter.id]}
                  </option>
                ))}
              </select>
            </label>
            <label className="model-field model-field-wide">
              <span>Download URL</span>
              <input
                type="url"
                value={form.url}
                onChange={(event) => setForm({ ...form, url: event.target.value })}
                onBlur={() => {
                  if (!form.filename.trim()) {
                    const guess = filenameFromUrl(form.url)
                    if (guess) setForm((current) => ({ ...current, filename: guess }))
                  }
                }}
                placeholder="https://huggingface.co/…/model.gguf"
                required
              />
            </label>
            <label className="model-field">
              <span>File name</span>
              <input
                value={form.filename}
                onChange={(event) => setForm({ ...form, filename: event.target.value })}
                placeholder="model.gguf (from the URL)"
              />
            </label>
            <label className="model-field">
              <span>Size in GB (optional)</span>
              <input
                type="number"
                min={0}
                step={0.01}
                value={form.size_gb}
                onChange={(event) => setForm({ ...form, size_gb: event.target.value })}
                placeholder="read from the server"
              />
            </label>
            <label className="model-field model-field-wide">
              <span>SHA-256 (optional, checked after download)</span>
              <input
                value={form.sha256}
                onChange={(event) => setForm({ ...form, sha256: event.target.value })}
                placeholder="64 hexadecimal characters"
                pattern="[0-9a-fA-F]{64}"
              />
            </label>
          </div>
          <p className="field-hint">{KIND_HINT[form.kind]} The file is not downloaded until you ask for it.</p>
          {addError ? (
            <p className="warn-line">
              <Icon name="alert" size={13} />
              {addError}
            </p>
          ) : null}
          <div className="model-add-actions">
            <button type="button" className="btn sm ghost" onClick={() => setAddOpen(false)}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn sm"
              disabled={adding || !form.label.trim() || !form.url.trim()}
            >
              {adding ? 'Adding…' : 'Add to shelf'}
            </button>
          </div>
        </form>
      ) : null}

      {models.length ? (
        <div className="model-grid">
          {models.map((model) => {
            const row = rows[model.id]
            const verification = row?.verify
            return (
              <article className={`model-card${model.active ? ' is-active' : ''}`} key={model.id}>
                <header className="model-card-head">
                  <span className={`model-kind kind-${model.kind}`}>{KIND_LABEL[model.kind] ?? model.kind}</span>
                  <div className="model-badges">
                    {recommended.has(model.id) ? <span className="pill ok">picked for this PC</span> : null}
                    {model.custom ? <span className="pill">custom</span> : null}
                    {model.active ? <span className="pill accent">in use</span> : null}
                  </div>
                </header>

                <div className="model-card-body">
                  <h4>{model.label}</h4>
                  <p className="model-meta">{model.speed}</p>
                  <div className="model-facts">
                    <span className="num">
                      {model.size_gb > 0 ? `${model.size_gb.toFixed(model.size_gb < 0.1 ? 2 : 1)} GB` : 'size unknown'}
                    </span>
                    <span className="model-dot" aria-hidden="true" />
                    <span>{model.installed ? 'ready' : 'not downloaded'}</span>
                    {!model.fits ? (
                      <>
                        <span className="model-dot" aria-hidden="true" />
                        <span className="model-warn">needs more free memory</span>
                      </>
                    ) : null}
                  </div>
                </div>

                {row?.jobId && !row.error ? (
                  <div className="model-progress">
                    <div className="meter" aria-hidden="true">
                      <i style={{ width: `${Math.round(row.pct * 100)}%` }} />
                    </div>
                    <span className="num">
                      {row.detail || 'downloading'} · {Math.round(row.pct * 100)}%
                    </span>
                  </div>
                ) : null}
                {row?.error ? (
                  <p className="warn-line">
                    <Icon name="alert" size={12} />
                    {row.error}
                  </p>
                ) : null}
                {row?.verifyError ? (
                  <p className="warn-line">
                    <Icon name="alert" size={12} />
                    Check failed: {row.verifyError}
                  </p>
                ) : null}

                {verification ? (
                  <details className={`model-check ${verification.ok ? 'is-ok' : 'is-bad'}`} open={!verification.ok}>
                    <summary>
                      <Icon name={verification.ok ? 'check' : 'alert'} size={12} />
                      <span>{verification.ok ? 'Check passed' : 'Check found a problem'}</span>
                      <span className="model-check-time num">{verification.took_ms} ms</span>
                    </summary>
                    <ul>
                      {verification.checks.map((check) => (
                        <li key={check.name} data-ok={check.ok} data-skipped={check.skipped || undefined}>
                          <Icon name={check.skipped ? 'info' : check.ok ? 'check' : 'x'} size={11} />
                          <b>{CHECK_LABEL[check.name] ?? check.name}</b>
                          <span>{check.detail}</span>
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : null}

                <footer className="model-card-actions">
                  {!model.installed ? (
                    <button
                      type="button"
                      className="btn sm"
                      disabled={Boolean(row?.jobId)}
                      onClick={() => void download(model)}
                    >
                      <Icon name="download" size={13} />
                      {row?.jobId ? 'Downloading' : 'Download'}
                    </button>
                  ) : (
                    <>
                      {ACTIVATABLE.has(model.kind) ? (
                        <button
                          type="button"
                          className="btn sm"
                          disabled={model.active || row?.verifying}
                          onClick={() => void activate(model)}
                        >
                          {model.active ? 'In use' : 'Use model'}
                        </button>
                      ) : (
                        <span className="pill ok">installed</span>
                      )}
                      <button
                        type="button"
                        className="btn sm ghost"
                        disabled={row?.verifying || Boolean(row?.jobId)}
                        onClick={() => void verifyOne(model)}
                      >
                        <Icon name="check" size={12} />
                        {row?.verifying ? 'Checking…' : 'Check'}
                      </button>
                    </>
                  )}
                  {model.custom ? (
                    <IconButton
                      icon="trash"
                      label={`Remove ${model.label}`}
                      size="sm"
                      className="model-remove"
                      disabled={row?.verifying}
                      onClick={() => void remove(model)}
                    />
                  ) : null}
                </footer>
              </article>
            )
          })}
        </div>
      ) : (
        <div className="model-empty">
          <Icon name="search" size={16} />
          <p>No model matches “{query || kind}”.</p>
          <button type="button" className="btn sm ghost" onClick={() => { setKind('all'); setQuery('') }}>
            Show everything
          </button>
        </div>
      )}

      {error ? (
        <p className="warn-line">
          <Icon name="alert" size={13} />
          {error}
        </p>
      ) : null}
    </div>
  )
}

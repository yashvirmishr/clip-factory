import { useEffect, useState } from 'react'
import { api, formatBytes } from '../api'
import type { StorageSummary } from '../types'
import { Icon } from '../workspace/Icon'

const CLEAR_COPY: Record<string, { label: string; confirm: string }> = {
  renders: {
    label: 'Clear rendered clips',
    confirm: 'Delete every rendered clip? Sources, analysis and verdicts stay. Uploaded posts are not affected.',
  },
  exports: {
    label: 'Clear export folders',
    confirm: 'Delete the export folders on disk? Sources and rendered clips stay.',
  },
  artifacts: {
    label: 'Clear analysis data',
    confirm: 'Delete analysis data and preview copies? Sources stay, but each one must be analyzed again to get its clips back.',
  },
}

/** Disk use in the app data folder, with clear buttons for rebuildable items. */
export function StoragePanel() {
  const [summary, setSummary] = useState<StorageSummary | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const load = () => {
    api
      .storage()
      .then((next) => {
        setSummary(next)
        setError('')
      })
      .catch((failure) => setError((failure as Error).message))
  }

  useEffect(load, [])

  const clean = async (target: string) => {
    const copy = CLEAR_COPY[target]
    if (!copy || !window.confirm(copy.confirm)) return
    setBusy(target)
    setError('')
    setMessage('')
    try {
      const result = await api.cleanStorage([target])
      setSummary(result.storage)
      setMessage(`Freed ${formatBytes(result.freed_bytes)} (${result.removed_files} files).`)
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(null)
    }
  }

  if (!summary) {
    return <p className="panel-note">{error || 'Reading disk use…'}</p>
  }

  const used = summary.entries.reduce((total, entry) => total + entry.bytes, 0)
  const shown = summary.entries.filter((entry) => entry.bytes > 0 || entry.cleanable)

  return (
    <div className="storage-panel">
      <div className="storage-head">
        <div>
          <p className="field-hint">
            {formatBytes(used)} used in {summary.data_dir} · {summary.free_gb} GB free on this disk
          </p>
        </div>
        <button type="button" className="btn sm ghost" onClick={load} disabled={busy !== null}>
          <Icon name="refresh" size={12} />
          Refresh
        </button>
      </div>

      {shown.length ? (
        <ul className="storage-list">
          {shown.map((entry) => (
            <li key={entry.name} className="storage-row">
              <span className="storage-label">{entry.label}</span>
              <span className="num storage-size">{formatBytes(entry.bytes)}</span>
              {entry.cleanable && CLEAR_COPY[entry.name] ? (
                <button
                  type="button"
                  className="btn sm ghost"
                  disabled={busy !== null || entry.bytes === 0}
                  onClick={() => void clean(entry.name)}
                >
                  {busy === entry.name ? 'Clearing…' : CLEAR_COPY[entry.name].label}
                </button>
              ) : (
                <span className="field-hint">kept</span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="panel-note">Nothing is stored yet.</p>
      )}

      {message ? <p className="runner-note" data-tone="ok">{message}</p> : null}
      {error ? <p className="warn-line">{error}</p> : null}
    </div>
  )
}

import { useEffect, useState } from 'react'
import { api } from '../api'
import type { Captions } from '../types'
import { Icon } from '../workspace/Icon'

interface DraftWord {
  text: string
  start: number
  end: number
}

interface CaptionWordsProps {
  sourceId: string
  clipId: string
  pages: Captions['pages']
  edited?: boolean
  onSaved: (captions: Captions) => void
  onNotify: (kind: 'ok' | 'error' | 'info', message: string) => void
}

/**
 * Fix the words that appear on screen. Timings stay as they are; the server
 * re-checks page length, reading speed and ordering when the edit is saved.
 */
export function CaptionWords({ sourceId, clipId, pages, edited, onSaved, onNotify }: CaptionWordsProps) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<DraftWord[][]>([])
  const [busy, setBusy] = useState<'save' | 'reset' | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    setEditing(false)
    setDraft([])
    setError('')
  }, [clipId, sourceId])

  const start = () => {
    setDraft(pages.map((page) => page.words.map((word) => ({ ...word }))))
    setError('')
    setEditing(true)
  }

  const setWord = (pageIndex: number, wordIndex: number, text: string) => {
    setDraft((current) =>
      current.map((words, p) =>
        p === pageIndex ? words.map((word, w) => (w === wordIndex ? { ...word, text } : word)) : words,
      ),
    )
  }

  const save = async () => {
    const cleaned = draft.map((words) => words.map((word) => ({ ...word, text: word.text.trim() })))
    if (cleaned.some((words) => words.length === 0 || words.some((word) => !word.text))) {
      setError('Every word needs text. Use Reset to go back to the transcript.')
      return
    }
    setBusy('save')
    setError('')
    try {
      const payload = await api.saveCaptions(sourceId, clipId, cleaned)
      onSaved(payload)
      setEditing(false)
      onNotify('ok', 'Caption words saved. Render again to update the MP4.')
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(null)
    }
  }

  const reset = async () => {
    setBusy('reset')
    setError('')
    try {
      const payload = await api.resetCaptions(sourceId, clipId)
      onSaved(payload)
      setEditing(false)
      onNotify('info', 'Caption words are back to the transcript.')
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(null)
    }
  }

  if (!pages.length) return null

  return (
    <section className="caption-edit">
      <div className="caption-edit-head">
        <div>
          <span className="label">Words</span>
          <p className="field-hint">
            {edited
              ? 'This clip has edited words. Reset puts the transcript back.'
              : 'Fix a wrong word before rendering. Timings stay the same.'}
          </p>
        </div>
        {!editing ? (
          <div className="caption-edit-actions">
            <button type="button" className="btn sm ghost" onClick={start}>
              <Icon name="scissors" size={12} />
              Edit words
            </button>
            {edited ? (
              <button type="button" className="btn sm ghost" disabled={busy !== null} onClick={() => void reset()}>
                {busy === 'reset' ? 'Resetting…' : 'Reset'}
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      {editing ? (
        <div className="caption-edit-body">
          {draft.map((words, pageIndex) => (
            <div className="caption-edit-page" key={pageIndex}>
              <span className="caption-edit-time num">{pages[pageIndex]?.start.toFixed(2)}s</span>
              <div className="caption-edit-words">
                {words.map((word, wordIndex) => (
                  <input
                    key={wordIndex}
                    className="caption-word-input"
                    value={word.text}
                    aria-label={`Page ${pageIndex + 1} word ${wordIndex + 1}`}
                    spellCheck={false}
                    style={{ width: `${Math.max(3, word.text.length + 1)}ch` }}
                    onChange={(event) => setWord(pageIndex, wordIndex, event.target.value)}
                  />
                ))}
              </div>
            </div>
          ))}
          {error ? <p className="warn-line">{error}</p> : null}
          <div className="caption-edit-actions">
            <button type="button" className="btn sm ghost" disabled={busy !== null} onClick={() => setEditing(false)}>
              Cancel
            </button>
            <button type="button" className="btn sm primary" disabled={busy !== null} onClick={() => void save()}>
              {busy === 'save' ? 'Saving…' : 'Save words'}
            </button>
          </div>
        </div>
      ) : null}

      {!editing && error ? <p className="warn-line">{error}</p> : null}
    </section>
  )
}

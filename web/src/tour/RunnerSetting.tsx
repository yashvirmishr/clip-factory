import { useEffect, useState } from 'react'
import { api } from '../api'
import type { RunnerSettings, RunnerStatus } from '../types'

const EXAMPLES = 'http://127.0.0.1:8080'

/**
 * Picking the scoring model is optional and always has been. The app can start
 * and stop llama-server itself with an installed scoring model, or you can
 * point it at one you run yourself. This is the one place both live.
 */
export function RunnerSetting() {
  const [settings, setSettings] = useState<RunnerSettings | null>(null)
  const [runner, setRunner] = useState<RunnerStatus | null>(null)
  const [modelId, setModelId] = useState('')
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState<'test' | 'save' | 'start' | 'stop' | null>(null)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'ok' | 'bad' | 'muted'>('muted')

  const load = () => {
    void api
      .runnerSettings()
      .then((next) => {
        setSettings(next)
        setUrl(next.url)
        if (next.managed) {
          setRunner(next.managed)
          setModelId((current) =>
            current && next.managed?.models.some((model) => model.id === current)
              ? current
              : next.managed?.models[0]?.id ?? '',
          )
        }
        if (next.url && next.reachable) {
          setTone('ok')
          setMessage(next.models.length ? `Reachable, ${next.models.length} model(s) loaded.` : 'Reachable.')
        } else if (!next.url) {
          setTone('muted')
          setMessage('')
        }
      })
      .catch(() => {
        setSettings(null)
        void api.runnerStatus().then(setRunner).catch(() => {})
      })
  }

  useEffect(load, [])

  // While a model is loading, ask until it answers. Large models take a while.
  useEffect(() => {
    if (!runner || runner.state !== 'starting') return
    const timer = window.setInterval(() => {
      void api
        .runnerStatus()
        .then((next) => {
          setRunner(next)
          if (next.state === 'running') load()
          if (next.state === 'error') setTone('bad')
        })
        .catch(() => {})
    }, 2500)
    return () => window.clearInterval(timer)
  }, [runner?.state])

  const locked = settings?.source === 'env'

  const test = () => {
    setBusy('test')
    setMessage('')
    void api
      .testRunner(url)
      .then((probe) => {
        setTone(probe.reachable ? 'ok' : 'bad')
        setMessage(
          probe.reachable
            ? probe.models.length
              ? `Reachable, ${probe.models.length} model(s) loaded.`
              : 'Reachable, but no model is loaded yet.'
            : probe.error,
        )
      })
      .catch((problem) => {
        setTone('bad')
        setMessage(String(problem))
      })
      .finally(() => setBusy(null))
  }

  const save = () => {
    setBusy('save')
    void api
      .saveRunner(url)
      .then((next) => {
        setSettings(next)
        setUrl(next.url)
        setTone(next.url && next.reachable ? 'ok' : 'muted')
        setMessage(
          !next.url
            ? 'Cleared. Scoring uses the built-in rules.'
            : next.reachable
              ? 'Saved. Scoring uses its model on the next analysis.'
              : 'Saved. Nothing answers there yet, so scoring keeps using the built-in rules until it does.',
        )
      })
      .catch((problem) => {
        setTone('bad')
        setMessage(String(problem))
      })
      .finally(() => setBusy(null))
  }

  const start = () => {
    setBusy('start')
    setMessage('')
    void api
      .startRunner(modelId)
      .then((next) => {
        setRunner(next)
        if (next.state === 'running') {
          setTone('ok')
          setMessage('Running. Scoring uses this model on the next analysis.')
          load()
        } else if (next.state === 'starting') {
          setTone('muted')
          setMessage('Loading the model. This can take a minute on a slow machine.')
        } else if (next.state === 'error') {
          setTone('bad')
          setMessage(next.error || 'The model runner could not start.')
        }
      })
      .catch((problem) => {
        setTone('bad')
        setMessage((problem as Error).message || String(problem))
      })
      .finally(() => setBusy(null))
  }

  const stop = () => {
    setBusy('stop')
    void api
      .stopRunner()
      .then((next) => {
        setRunner(next)
        setTone('muted')
        setMessage('Stopped. Scoring uses the built-in rules until a model is running.')
        load()
      })
      .catch((problem) => {
        setTone('bad')
        setMessage(String(problem))
      })
      .finally(() => setBusy(null))
  }

  const running = Boolean(runner && (runner.running || runner.state === 'starting'))
  const reachable = Boolean(running || settings?.reachable)
  const models = runner?.models ?? []

  return (
    <div className="runner-setting">
      <div className="runner-head">
        <div>
          <p className="field-hint">
            Optional. Start an installed scoring model here, or point this at a llama-server you already
            run. Without one, the built-in rules rank clips.
          </p>
        </div>
        <span className="setup-pill" data-tone={reachable ? 'ok' : undefined}>
          {runner?.state === 'starting'
            ? 'loading'
            : running
              ? 'running'
              : settings?.reachable
                ? 'reachable'
                : 'built-in'}
        </span>
      </div>

      {runner ? (
        <div className="runner-managed">
          {models.length ? (
            <div className="runner-row">
              <label className="runner-field">
                <span>Model</span>
                <select
                  value={modelId}
                  disabled={running || busy !== null}
                  onChange={(event) => setModelId(event.target.value)}
                >
                  {models.map((model) => (
                    <option key={model.id || model.filename} value={model.id}>
                      {model.label}
                    </option>
                  ))}
                </select>
              </label>
              {running ? (
                <button type="button" className="btn sm ghost" disabled={busy !== null} onClick={stop}>
                  {busy === 'stop' ? 'Stopping…' : 'Stop model'}
                </button>
              ) : (
                <button
                  type="button"
                  className="btn sm primary"
                  disabled={busy !== null || !runner.installed}
                  onClick={start}
                >
                  {busy === 'start' ? 'Starting…' : 'Start model'}
                </button>
              )}
            </div>
          ) : (
            <p className="runner-note">
              Download a scoring model in Models above, then start it here. Scoring uses the built-in rules
              until then.
            </p>
          )}
          {!runner.installed ? (
            <p className="runner-note">
              llama-server is not installed yet
              {runner.automatic_install ? '. Install it under Programs above, then press Start.' : '. Install it, or set an address below.'}
            </p>
          ) : null}
          {runner.running && runner.url ? (
            <p className="runner-note" data-tone="ok">
              Running {runner.model} at {runner.url}
            </p>
          ) : null}
          {runner.state === 'error' && runner.error ? (
            <p className="runner-note" data-tone="bad">
              {runner.error}
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="runner-row">
        <label className="runner-field">
          <span>Address</span>
          <input
            type="url"
            value={url}
            readOnly={locked}
            spellCheck={false}
            placeholder={EXAMPLES}
            onChange={(event) => setUrl(event.target.value)}
            aria-describedby="runner-note"
          />
        </label>
        {!locked ? (
          <>
            <button type="button" className="btn sm ghost" disabled={busy !== null} onClick={test}>
              {busy === 'test' ? 'Testing…' : 'Test'}
            </button>
            <button type="button" className="btn sm primary" disabled={busy !== null} onClick={save}>
              {busy === 'save' ? 'Saving…' : 'Save'}
            </button>
          </>
        ) : null}
      </div>

      <p id="runner-note" className="runner-note" data-tone={tone}>
        {locked
          ? 'This address is set by your environment (CLIPPER_LLAMA_URL). Remove it there to change it here.'
          : message || 'Leave it empty to use the built-in rules.'}
      </p>
    </div>
  )
}

import { ArrowRight, CheckCircle, FileArrowUp, Info, ShieldCheck, UploadSimple, Warning } from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import type { Nav } from '../App'
import { ApiError, api, type DatasetInfo, type Health, type Preview } from '../api'
import { Button, Panel, cx, shortHash } from '../ui'

const FORMAT_DOC = 'https://github.com/Kadaru242003/processguard/blob/main/docs/IMPORT_FORMAT.md'
const EXAMPLE_FILE = '/examples/sweep_four_levels.json'

/** Questions that fit any upload: they name only the upload's own scenario ids and the required metrics. */
function examples(ds: DatasetInfo): string[] {
  const ids = ds.scenarios.map((s) => s.id)
  const out = ['Which scenario has the lowest effluent quality index?']
  if (ds.metrics.includes('viol_days_SNH')) out.unshift('Keep ammonia violations at or below 5 days and minimize aeration energy.')
  if (ids.length >= 2) out.push(`Compare ${ids[0]} and ${ids[ids.length - 1]} on operating cost.`)
  out.push('Would 1.25x aeration be better?')
  return out
}

export function UploadPage({ nav, health }: { nav: Nav; health: Health | null }) {
  const [datasets, setDatasets] = useState<DatasetInfo[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [rejected, setRejected] = useState<{ code: string; message: string } | null>(null)
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [drag, setDrag] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const enabled = health?.public_demo === true

  useEffect(() => {
    if (!enabled) return
    api.datasets().then((r) => {
      setDatasets(r.datasets)
      if (r.datasets.length) setSelected((s) => s ?? r.datasets[r.datasets.length - 1].id)
    }).catch(() => setDatasets([]))
  }, [enabled])

  const ds = datasets.find((d) => d.id === selected) || null

  useEffect(() => {
    window.clearTimeout(timer.current)
    if (!text.trim() || !ds) {
      setPreview(null)
      return
    }
    timer.current = window.setTimeout(() => {
      api.preview(text, ds.id).then(setPreview).catch(() => setPreview(null))
    }, 250)
    return () => window.clearTimeout(timer.current)
  }, [text, ds])

  async function send(body: Blob | string) {
    setUploading(true)
    setRejected(null)
    try {
      const d = await api.uploadDataset(body)
      setDatasets((prev) => [...prev.filter((x) => x.id !== d.id), d])
      setSelected(d.id)
      setText('')
    } catch (e) {
      setRejected(e instanceof ApiError ? { code: e.code, message: e.message } : { code: 'ERROR', message: String(e) })
    } finally {
      setUploading(false)
    }
  }

  async function useExample() {
    const r = await fetch(EXAMPLE_FILE)
    if (!r.ok) return setRejected({ code: 'ERROR', message: 'the example file is not available' })
    await send(await r.blob())
  }

  async function run(t: string) {
    if (!ds) return
    setBusy(true)
    setError('')
    try {
      const r = await api.create(t, { review: false, datasetId: ds.id })
      nav(`/a/${r.id}`)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
      setBusy(false)
    }
  }

  const unsupported = preview?.interpreted.unsupported || []
  return (
    <div className="grid gap-8 pt-8 sm:pt-10" data-testid="upload-page">
      <section className="grid max-w-[78ch] gap-4">
        <span className="inline-flex w-fit items-center gap-1.5 rounded-full border border-line bg-sunken px-3 py-1 text-[13px] font-medium text-ink-2">
          <FileArrowUp size={15} weight="bold" /> Your own simulation results
        </span>
        <h1 className="text-balance text-[30px] font-semibold leading-[1.1] tracking-[-0.02em] sm:text-[38px]">
          Screen results you simulated yourself, with the same checks.
        </h1>
        <p className="text-[17px] leading-relaxed text-ink-2">
          Upload a file in the documented <a className="font-medium text-accent hover:underline" href={FORMAT_DOC} target="_blank" rel="noreferrer">processguard-runs/1 format</a> and ask about it in words.
          The answer is decided in code from your file's values, every number links back to the value it came from, and the written explanation passes the same verifier.
        </p>
      </section>

      <section className="grid gap-6 xl:grid-cols-12">
        <div className="grid content-start gap-6 xl:col-span-7">
          {!enabled ? (
            <Panel className="grid gap-2 p-5" data-testid="upload-disabled">
              <h2 className="flex items-center gap-2 text-lg font-semibold"><Info size={20} /> Uploads are switched on in the public demo</h2>
              <p className="text-ink-2">On a local copy, ask about a file from the command line instead:</p>
              <pre className="overflow-x-auto rounded-[var(--radius-control)] bg-sunken p-3 text-[13px]">python3 -m processguard.byo evals/byo/uploads/sweep_four_levels.json "Which scenario has the lowest EQI?"</pre>
            </Panel>
          ) : (
            <Panel className="grid gap-4 p-5">
              <h2 className="text-lg font-semibold">1. Add a results file</h2>
              <div
                onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
                onDragLeave={() => setDrag(false)}
                onDrop={(e) => {
                  e.preventDefault()
                  setDrag(false)
                  const f = e.dataTransfer.files?.[0]
                  if (f) void send(f)
                }}
                className={cx('grid place-items-center gap-3 rounded-[var(--radius-panel)] border-2 border-dashed px-6 py-8 text-center',
                  drag ? 'border-accent bg-accent-soft' : 'border-line')}
              >
                <UploadSimple size={28} className="text-muted" />
                <p className="text-[15px] text-ink-2">Drop a <span className="num">.json</span> file here, up to 64 KB.</p>
                <div className="flex flex-wrap justify-center gap-2">
                  <Button onClick={() => fileInput.current?.click()} disabled={uploading} data-testid="choose-file">
                    <FileArrowUp size={16} /> Choose a file
                  </Button>
                  <Button variant="secondary" onClick={() => void useExample()} disabled={uploading} data-testid="use-example">
                    Use the example (four aeration levels)
                  </Button>
                </div>
                <input
                  ref={fileInput}
                  type="file"
                  accept="application/json,.json"
                  className="hidden"
                  data-testid="file-input"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) void send(f)
                    e.target.value = ''
                  }}
                />
              </div>
              {uploading && <p className="text-sm text-muted">Checking and hashing the file…</p>}
              {rejected && (
                <div role="alert" className="grid gap-1 rounded-[var(--radius-control)] border border-fail-line bg-fail-soft px-4 py-3 text-fail" data-testid="upload-rejected">
                  <span className="flex items-center gap-2 font-semibold"><Warning size={18} weight="fill" /> The file was not accepted <span className="num text-xs">{rejected.code}</span></span>
                  <span className="text-sm">{rejected.message}</span>
                </div>
              )}
              {datasets.length > 1 && (
                <label className="grid gap-1 text-sm">
                  <span className="text-muted">Your files in this session</span>
                  <select value={selected ?? ''} onChange={(e) => setSelected(e.target.value)} className="rounded-[var(--radius-control)] border border-line bg-surface px-3 py-2">
                    {datasets.map((d) => <option key={d.id} value={d.id}>{d.scenarios.map((s) => s.id).join(', ')} · {shortHash(d.sha256)}</option>)}
                  </select>
                </label>
              )}
            </Panel>
          )}

          {ds && (
            <Panel className="grid gap-4 p-5" data-testid="dataset-card">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <h2 className="text-lg font-semibold">2. Ask about it</h2>
                <span className="num rounded-full border border-line px-2.5 py-0.5 text-xs text-muted" title={`SHA-256 ${ds.sha256}`}>SHA-256 {shortHash(ds.sha256)}</span>
              </div>
              <textarea
                value={text}
                onChange={(e) => setText(e.target.value)}
                rows={3}
                maxLength={2000}
                placeholder="For example: Keep ammonia violations at or below 5 days and minimize aeration energy."
                className="w-full resize-y rounded-[var(--radius-control)] border border-line bg-surface px-3 py-2.5 text-[16px] leading-relaxed"
                data-testid="upload-question"
              />
              <div className="flex flex-wrap gap-2">
                {examples(ds).map((q) => (
                  <button key={q} onClick={() => setText(q)} className="rounded-full border border-line px-3 py-1 text-left text-[13px] text-ink-2 hover:border-accent hover:text-ink">
                    {q}
                  </button>
                ))}
              </div>
              {preview && (
                <p className={cx('text-sm', unsupported.length ? 'text-sens' : 'text-muted')} data-testid="upload-preview">
                  {unsupported.length
                    ? `Part of this will be declined: ${unsupported.map((u) => u.explanation).join(' ')}`
                    : preview.validator.status === 'valid'
                      ? `Understood: ${preview.request?.constraints.length || 0} limit(s), scenarios ${preview.request?.scenario_ids.join(', ')}.`
                      : 'It will ask you a short question before it runs.'}
                </p>
              )}
              <div className="flex flex-wrap items-center gap-3">
                <Button onClick={() => void run(text)} disabled={busy || !text.trim()} data-testid="upload-run">
                  Screen my results <ArrowRight size={16} weight="bold" />
                </Button>
                {error && <span role="alert" className="text-sm font-medium text-fail">{error}</span>}
              </div>
            </Panel>
          )}
        </div>

        <aside className="grid content-start gap-6 xl:col-span-5">
          {ds && (
            <Panel className="grid gap-3 p-5">
              <h2 className="text-base font-semibold">What your file holds</h2>
              <table className="w-full text-sm">
                <tbody>
                  {ds.scenarios.map((s) => (
                    <tr key={s.id} className="border-t border-line first:border-t-0">
                      <th scope="row" className="num py-1.5 pr-3 text-left font-semibold">{s.id}</th>
                      <td className="py-1.5 text-ink-2">{s.label}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
                <dt className="text-muted">Timesteps</dt><dd>1 minute and 15 minutes (both required)</dd>
                <dt className="text-muted">Metrics</dt><dd>{ds.metrics.length} of the registry's metrics, units checked</dd>
                <dt className="text-muted">Effluent limits</dt>
                <dd data-testid="limits-basis">
                  {ds.limits_basis === 'bsm2'
                    ? 'The BSM2 benchmark limits, as the file declares.'
                    : `Your own limits (${Object.entries(ds.effluent_limits_g_m3).map(([k, v]) => `${k} ${v} g/m3`).join(', ')}). They are not the BSM2 limits, so results are not compared with the built-in runs.`}
                </dd>
              </dl>
            </Panel>
          )}
          <Panel className="grid gap-3 p-5" data-testid="upload-rules">
            <h2 className="flex items-center gap-2 text-base font-semibold"><ShieldCheck size={18} weight="fill" className="text-pass" /> How your file is handled</h2>
            <ul className="grid gap-2 text-sm text-ink-2">
              {[
                'Every value is used as your file gives it. ProcessGuard does not check the simulation itself.',
                'Simulation only. Not plant data, and not for operating a real plant.',
                "Nothing written in the file, such as labels or notes, is sent to the model. It sees scenario ids and metric names only.",
                'Only you can see your files and answers. Each file is deleted 24 hours after upload.',
                'Questions about your files have their own small model budget, kept apart from the demo.',
              ].map((t) => (
                <li key={t} className="flex gap-2"><CheckCircle size={16} weight="fill" className="mt-0.5 shrink-0 text-pass" /> {t}</li>
              ))}
            </ul>
          </Panel>
        </aside>
      </section>
    </div>
  )
}

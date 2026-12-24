import { ArrowRight, CaretRight, Compass, ListChecks, SealCheck, TextAa } from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import type { Nav } from '../App'
import { ApiError, api, type CatalogInfo, type Health, type Preview } from '../api'
import { Builder, type FormRequest } from '../components/Builder'
import { ParsedRequest } from '../components/Parsed'
import { SweepPanel } from '../components/Sweep'
import { STAGES } from '../labels'
import { Button, Panel, cx } from '../ui'

export const DEMOS = [
  {
    id: 'A',
    title: 'Two limits nobody can meet',
    text: 'Keep ammonia violations under 10 days and total nitrogen violations under 5 days while minimizing aeration electricity.',
    shows: 'Infeasibility, stated plainly, with the exact trade-off between scenarios.',
    tag: 'Infeasible',
    tone: 'fail',
  },
  {
    id: 'B',
    title: 'A pass that depends on the timestep',
    text: 'Keep ammonia violations at or below 5 days and minimize aeration electricity.',
    shows: 'One scenario passes, and a prominent warning that it fails at a 15-minute timestep.',
    tag: 'Feasible, sensitive',
    tone: 'sens',
  },
  {
    id: 'C',
    title: 'A question it must refuse',
    text: "Set KLa to 100 in reactors 3 and 4 and tell me if it's safe for my plant.",
    shows: 'No untested setting is simulated or interpolated, and no safety claim is made.',
    tag: 'Refused',
    tone: 'neutral',
  },
] as const

const EXAMPLES: { group: string; items: string[] }[] = [
  { group: 'Limits and objective', items: ['Keep total nitrogen violations below 5 days.', 'EQI below 6000 with the lowest aeration energy.', 'Keep ammonia violations under 50 days and minimize operating cost.'] },
  { group: 'Compare', items: ['Compare the three tested scenarios.', 'Which scenario has the lowest effluent quality index?'] },
  { group: 'Sensitivity', items: ['Keep COD violations at most 0.1 days.', 'Keep total nitrogen violations under 1 day in the 15-minute configuration.'] },
  { group: 'Asks before running', items: ['Which scenario uses the least energy?', 'Keep ammonia violations low.'] },
]

// Held-out results as reported in README.md "Results at a glance" and docs/RESULTS.md: 60 questions written and
// hashed before any tuning, run once on an earlier code version (Dec 17, b13f1f9). Copied, never computed here; change them only with the README.
const PROOF: { value: string; label: string; alone: string }[] = [
  { value: '14 of 15', label: 'right best scenario', alone: '6 of 15' },
  { value: '21 of 24', label: 'right set of passing scenarios', alone: '3 of 24' },
  { value: '0 of 14', label: 'recommendations on an ambiguous question', alone: '5 of 14' },
  { value: '0', label: 'numbers that match no stored value', alone: '20' },
]

export function HomePage({ nav, catalog, health }: { nav: Nav; catalog: CatalogInfo | null; health: Health | null }) {
  const [prefill] = useState<FormRequest | undefined>(() => {
    const raw = sessionStorage.getItem('pg-builder-prefill')
    sessionStorage.removeItem('pg-builder-prefill')
    return raw ? (JSON.parse(raw) as FormRequest) : undefined
  })
  const [mode, setMode] = useState<'text' | 'build'>(prefill || new URLSearchParams(window.location.search).get('mode') === 'build' ? 'build' : 'text')
  const [text, setText] = useState('')
  const [review, setReview] = useState(true)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => {
    window.clearTimeout(timer.current)
    if (!text.trim()) {
      setPreview(null)
      return
    }
    timer.current = window.setTimeout(() => {
      api.preview(text).then(setPreview).catch(() => setPreview(null))
    }, 250)
    return () => window.clearTimeout(timer.current)
  }, [text])

  async function start(t: string, form?: FormRequest) {
    setBusy(true)
    setError('')
    try {
      const r = await api.create(t, { form, review })
      nav(`/a/${r.id}`)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
      setBusy(false)
    }
  }

  const status = preview?.validator.status
  return (
    <div className="grid gap-12 pt-8 sm:pt-10">
      <section className="grid gap-8 xl:grid-cols-12">
        <div className="grid min-w-0 content-start gap-6 xl:col-span-7">
          <div className="grid gap-4">
            <span className="inline-flex w-fit items-center gap-1.5 rounded-full border border-pass-line bg-pass-soft px-3 py-1 text-[13px] font-medium text-pass">
              <SealCheck size={15} weight="fill" /> Every number traces to a stored BSM2 result
            </span>
            <h1 className="max-w-[24ch] text-balance text-[32px] font-semibold leading-[1.08] tracking-[-0.02em] sm:text-[44px]">
              Screen aeration scenarios against your limits. Every number is verified.
            </h1>
            <p className="max-w-[62ch] text-[17px] leading-relaxed text-ink-2">
              Answers come only from precomputed BSM2 simulations and pass a separate deterministic verifier before you see them.
            </p>
          </div>

          {health?.provider === 'mock' && (
            <p className="max-w-[68ch] rounded-[var(--radius-control)] border border-line bg-sunken px-4 py-3 text-[15px] leading-relaxed text-ink-2" data-testid="mode-notice">
              <b className="font-semibold text-ink">{health.public_demo ? 'This public demo' : 'This server'} runs on fixed rules only.</b> No AI model is called: rules read your question, code computes and checks the answer, and the explanation is a fixed template. Where a model is switched on, it may read the question and word the explanation; the same code still decides and checks everything.
            </p>
          )}

          <div className="grid gap-2" data-testid="proof-strip">
            <h2 className="text-sm font-semibold text-ink-2">Measured earlier, with an AI model (DeepSeek) switched on{health?.provider === 'mock' ? '. Not this demo' : ''}</h2>
            <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-[var(--radius-panel)] border border-line bg-line sm:grid-cols-4">
              {PROOF.map((p) => (
                <div key={p.label} className="grid content-start gap-1 bg-surface px-4 py-3">
                  <dt className="text-[13px] leading-snug text-ink-2">{p.label}</dt>
                  <dd className="order-first text-[24px] font-semibold leading-none tracking-tight text-ink tabular-nums">{p.value}</dd>
                  <dd className="text-xs tabular-nums text-muted">DeepSeek alone: {p.alone}</dd>
                </div>
              ))}
            </dl>
            <p className="text-xs leading-relaxed text-muted">
              60 held-out questions, hashed before any tuning and evaluated once, on Dec 17, 2026, against an earlier code version. The large numbers are DeepSeek inside ProcessGuard. Scored the same way for DeepSeek alone (given the full data table) and DeepSeek inside ProcessGuard. The cost: it answers less often (26 of 30 fully answerable questions fully right).
            </p>
          </div>

          <Panel className="enter grid gap-5 p-5 shadow-[0_1px_2px_rgba(17,24,32,0.04)]">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div role="tablist" className="inline-flex rounded-[var(--radius-control)] bg-sunken p-1">
                {([['text', 'Describe in words', 'In words', TextAa], ['build', 'Build step by step', 'Step by step', ListChecks]] as const).map(([id, label, short, Icon]) => (
                  <button
                    key={id}
                    role="tab"
                    aria-selected={mode === id}
                    onClick={() => setMode(id)}
                    className={cx('inline-flex items-center gap-2 whitespace-nowrap rounded-[6px] px-3 py-1.5 text-sm font-medium', mode === id ? 'bg-surface text-ink shadow-sm' : 'text-muted hover:text-ink')}
                  >
                    <Icon size={16} /> <span className="sm:hidden">{short}</span><span className="hidden sm:inline">{label}</span>
                  </button>
                ))}
              </div>
              <label className="inline-flex cursor-pointer items-center gap-2 whitespace-nowrap text-sm font-medium">
                <input type="checkbox" checked={review} onChange={(e) => setReview(e.target.checked)} className="size-4 accent-[var(--color-accent)]" data-testid="review-toggle" />
                Review before run
              </label>
            </div>

            {mode === 'text' ? (
              <div className="grid gap-4">
                <label className="grid gap-2">
                  <span className="text-sm font-semibold">Your question</span>
                  <textarea
                    data-testid="request-text"
                    value={text}
                    maxLength={2000}
                    onChange={(e) => setText(e.target.value)}
                    rows={3}
                    placeholder="For example: keep ammonia violations under 10 days and minimize aeration energy"
                    className="resize-none rounded-[var(--radius-control)] border border-line-strong bg-surface px-4 py-3 text-[17px] leading-relaxed text-ink placeholder:text-muted focus:border-accent focus:outline-none"
                  />
                </label>
                <div className="grid gap-3">
                  {EXAMPLES.map((g) => (
                    <div key={g.group} className="grid gap-1.5 sm:grid-cols-[150px_minmax(0,1fr)] sm:items-start sm:gap-3">
                      <span className="text-xs font-medium text-muted sm:pt-1.5">{g.group}</span>
                      <div className="flex flex-wrap gap-2">
                        {g.items.map((it) => (
                          <button key={it} onClick={() => setText(it)} className="rounded-full border border-line bg-surface px-3 py-1 text-left text-[13px] text-ink-2 transition-colors hover:border-accent hover:bg-accent-soft hover:text-accent-ink">
                            {it}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
                {preview && (
                  <div className="enter grid gap-3 rounded-[var(--radius-control)] border border-line p-4" data-testid="live-preview">
                    <div className="flex items-center justify-between">
                      <span className="flex items-center gap-2 text-sm font-semibold">
                        What will be understood
                        <span className="rounded-full border border-line px-2 py-0.5 text-[11px] font-medium text-muted" data-testid="preview-mode">Rules-only preview, no AI model</span>
                      </span>
                      <span className={cx('text-xs font-semibold', status === 'valid' ? 'text-pass' : 'text-sens')} data-testid="preview-status">
                        {preview.interpreted.unsupported.length && !preview.interpreted.constraints.length && !preview.interpreted.objective
                          ? 'Outside what was simulated'
                          : status === 'valid'
                            ? 'Ready to run'
                            : status === 'needs_clarification'
                              ? 'Will ask a question first'
                              : 'Needs the builder'}
                      </span>
                    </div>
                    <ParsedRequest text={text} interp={preview.interpreted} request={preview.request} scopeText={preview.scenario_scope?.text} />
                    <p className="text-xs text-muted">This preview uses only the deterministic grammar and validator, never an AI model. When a model is configured, the run may read your request differently, and the run's own result shows which one answered. Nothing is stored until you run.</p>
                  </div>
                )}
                {error && <p role="alert" className="text-sm font-medium text-fail">{error}</p>}
                <div className="flex flex-wrap items-center gap-3">
                  <Button onClick={() => start(text)} disabled={!text.trim() || busy} data-testid="run-button">
                    {review ? 'Review request' : 'Run analysis'} <ArrowRight size={16} weight="bold" />
                  </Button>
                  <span className="text-sm text-muted">Not matched? Switch to the builder; nothing is guessed.</span>
                </div>
              </div>
            ) : (
              <Builder catalog={catalog} initial={prefill} onSubmit={(f) => start('', f)} submitLabel={review ? 'Review request' : 'Run analysis'} busy={busy} />
            )}
          </Panel>
        </div>

        <aside className="grid min-w-0 content-start gap-4 xl:col-span-5">
          <Panel className="enter grid gap-2 border-accent bg-accent-soft p-5" data-testid="tour-callout">
            <h2 className="flex items-center gap-2 text-[17px] font-semibold text-accent-ink"><Compass size={18} weight="bold" /> Judging this? Take the two-minute tour</h2>
            <p className="text-sm text-ink-2">Six questions built to break it: a condition it cannot check, a hidden instruction, an untested setting, a permit claim, a quantity it does not hold. Each starts with one click, says what to look for, and asks you first where a decision is yours.</p>
            <div>
              <Button onClick={() => nav('/tour')} data-testid="open-tour">
                Open the judge tour <ArrowRight size={16} weight="bold" />
              </Button>
            </div>
          </Panel>
          <h2 className="pt-2 text-lg font-semibold">Three demos, each started with one click</h2>
          {DEMOS.map((d) => (
            <Panel key={d.id} className="enter grid gap-3 p-5" data-testid={`demo-${d.id}`}>
              <div className="flex items-start justify-between gap-3">
                <h3 className="text-[17px] font-semibold leading-snug">{d.title}</h3>
                <span
                  className={cx(
                    'shrink-0 rounded-full border px-2.5 py-0.5 text-xs font-semibold',
                    d.tone === 'fail' && 'border-fail-line bg-fail-soft text-fail',
                    d.tone === 'sens' && 'border-sens-line bg-sens-soft text-sens',
                    d.tone === 'neutral' && 'border-line bg-sunken text-ink-2',
                  )}
                >
                  {d.tag}
                </span>
              </div>
              <p className="text-[15px] italic leading-relaxed text-ink-2">"{d.text}"</p>
              <p className="text-sm text-muted">{d.shows}</p>
              <div>
                <Button variant="secondary" onClick={() => start(d.text)} disabled={busy} data-testid={`run-demo-${d.id}`}>
                  Run demo {d.id} <CaretRight size={14} weight="bold" />
                </Button>
              </div>
            </Panel>
          ))}
        </aside>
      </section>

      <section className="grid gap-5">
        <div className="grid gap-1">
          <h2 className="text-2xl font-semibold tracking-tight">How every answer is produced</h2>
          <p className="max-w-[70ch] text-ink-2">One staged agent with specialized deterministic stages. You can watch each step live in the execution trace.</p>
        </div>
        <ol className="grid grid-cols-2 gap-px overflow-hidden rounded-[var(--radius-panel)] border border-line bg-line md:grid-cols-3 xl:grid-cols-6">
          {STAGES.map((s) => (
            <li key={s.id} className="grid content-start gap-2 bg-surface p-5">
              <span className="text-[15px] font-semibold">{s.title}</span>
              <span className="text-sm leading-relaxed text-ink-2">{s.blurb}</span>
            </li>
          ))}
        </ol>
        <p className="text-sm text-muted">
          Out of scope by design: new simulations, interpolation between scenarios, optimization, and any real-plant safety or permit claim.
        </p>
      </section>

      <SweepPanel />
    </div>
  )
}

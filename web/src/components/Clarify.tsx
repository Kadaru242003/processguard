import { HandPalm } from '@phosphor-icons/react'
import { useState } from 'react'
import type { CatalogInfo, Clarification, Interpreted } from '../api'
import { METRIC_GROUPS, OP_LABEL, metricLabel, metricOption, unitOf } from '../labels'
import { Builder, type FormRequest } from './Builder'
import { Button, Panel, cx } from '../ui'
import { OpenParts, clauseAnswer, type Decisions } from './OpenParts'

/** One card per open question. Nothing is defaulted: the run waits until every question is answered. */
/**
 * Builder start values for a form question: keep what was read cleanly (objective, configuration,
 * scenarios, priority and any limit outside a question) and leave out every limit the question is
 * about, so a held-back limit is never pre-filled. A limit on a metric the builder has no choice for (a concentration)
 * is left out too: the server keeps it, and the builder would show it as another metric in days.
 */
export function builderStart(interp: Interpreted | null | undefined, clarifications: Clarification[]): Partial<FormRequest> | undefined {
  if (!interp) return undefined
  const spans = clarifications.map((c) => (c.source_span || '').toLowerCase()).filter(Boolean)
  const held = (span?: string) => {
    const s = (span || '').toLowerCase()
    return !s || spans.some((q) => q.includes(s) || s.includes(q))
  }
  return {
    constraints: interp.constraints.filter((c) => !held(c.source_span) && METRIC_GROUPS.some((g) => g.ids.includes(c.metric))).map((c) => ({ metric: c.metric, operator: c.operator, value: c.value })),
    objective: interp.objective?.metric || undefined,
    config_id: interp.config_id || undefined,
    scenario_ids: interp.scenario_ids || undefined,
    priority_order: interp.priority_order || undefined,
  }
}

export function ClarifyCard({ text, clarifications, catalog, onSubmit, busy, error, interpreted }: {
  text: string; clarifications: Clarification[]; catalog: CatalogInfo | null
  onSubmit: (answers: Record<string, unknown>) => void; busy: boolean; error: string
  interpreted?: Interpreted | null
}) {
  const [answers, setAnswers] = useState<Record<string, unknown>>({})
  const [decisions, setDecisions] = useState<Decisions>({})
  const [partError, setPartError] = useState('')
  const formQs = clarifications.filter((c) => c.field === 'form')
  const open = (interpreted?.clause_ledger || []).filter((c) => c.status === 'open')
  const scenarioOpen = open.some((c) => c.kind === 'scenarios' || c.kind === 'scenario_id')
  const namesScenario = !!interpreted?.scenario_ids || (catalog?.scenarios || []).some((s) => text.toUpperCase().includes(s.id.toUpperCase()))
  const parts = open.filter((c) => c.kind !== 'scenarios' && c.kind !== 'scenario_id')
  const submitForm = (f: FormRequest) => {
    const { clauses, error: e } = clauseAnswer(Object.fromEntries(Object.entries(decisions).filter(([id]) => parts.some((p) => p.id === id))))
    setPartError(e || '')
    if (!e) onSubmit({ form: clauses ? { ...f, clauses } : f })
  }
  const others = clarifications.filter((c) => c.field !== 'form')
  const complete = others.every((_, i) => answers[String(clarifications.indexOf(others[i]))] !== undefined && answers[String(clarifications.indexOf(others[i]))] !== '')

  return (
    <Panel className="enter grid min-w-0 gap-5 border-2 border-sens-line p-5 sm:p-6" data-testid="clarify">
      <header className="flex items-start gap-3">
        <HandPalm size={28} weight="fill" className="shrink-0 text-sens" />
        <div className="grid gap-1">
          <h2 className="text-xl font-semibold">Your request needs a decision before anything runs</h2>
          <p className="text-[15px] text-ink-2">Part of it can be read in more than one way, is missing a detail, or sets a condition the stored results cannot check. ProcessGuard does not guess and does not drop it.</p>
        </div>
      </header>

      {others.map((c) => {
        const idx = String(clarifications.indexOf(c))
        const isThreshold = c.field.startsWith('threshold:')
        return (
          <fieldset key={idx} className="grid min-w-0 gap-3 rounded-[var(--radius-control)] border border-line p-4" data-testid="clarify-question">
            <legend className="px-1 text-[15px] font-semibold">{c.question}</legend>
            {c.source_span && <p className="text-sm text-muted">About your words: <q className="font-medium text-ink">{c.source_span}</q></p>}
            {isThreshold ? (
              <label className="grid max-w-[360px] gap-2">
                <span className="text-sm font-medium">
                  {metricLabel(c.pending?.metric)} {OP_LABEL[c.pending?.operator || '<='] || ''} {unitOf(c.pending?.metric || 'viol_days_SNH') === 'days' ? 'how many days?' : `what value (${unitOf(c.pending!.metric!) || 'index'})?`}
                </span>
                <input
                  data-testid="clarify-number"
                  inputMode="decimal"
                  className="num h-10 rounded-[var(--radius-control)] border border-line-strong px-3 focus:border-accent focus:outline-none"
                  onChange={(e) => setAnswers({ ...answers, [idx]: e.target.value === '' || !Number.isFinite(Number(e.target.value)) ? undefined : Number(e.target.value) })}
                />
              </label>
            ) : (
              <div className="grid gap-2 sm:grid-cols-3" role="radiogroup">
                {c.options.map((o) => {
                  const label = metricOption(o, catalog?.metrics)
                  const on = answers[idx] === o
                  return (
                    <button
                      key={o}
                      role="radio"
                      aria-checked={on}
                      data-testid={`option-${o}`}
                      onClick={() => setAnswers({ ...answers, [idx]: o })}
                      className={cx(
                        'grid gap-1 rounded-[var(--radius-control)] border p-3 text-left transition-colors',
                        on ? 'border-accent bg-accent-soft' : 'border-line-strong hover:border-ink-2',
                      )}
                    >
                      <span className="text-[15px] font-semibold">{label.title}</span>
                      {label.body && <span className="text-[13px] text-ink-2">{label.body}</span>}
                    </button>
                  )
                })}
              </div>
            )}
          </fieldset>
        )
      })}

      {others.length > 0 && (
        <div className="flex items-center gap-3">
          <Button onClick={() => onSubmit(answers)} disabled={!complete || busy} data-testid="clarify-submit">Answer and continue</Button>
          {error && <span role="alert" className="text-sm font-medium text-fail">{error}</span>}
        </div>
      )}

      {formQs.length > 0 && (
        <div className="grid min-w-0 gap-4 rounded-[var(--radius-control)] border border-line p-3 sm:p-4" data-testid="clarify-form">
          {formQs.map((c, i) => <p key={i} className="text-[15px] font-semibold">{c.question}</p>)}
          <OpenParts parts={parts} value={decisions} onChange={setDecisions} catalog={catalog} />
          <p className="text-sm text-muted">Limits, goal and scenarios for the rest of the request are below. Your original words stay attached to this analysis: <q>{text}</q></p>
          <Builder catalog={catalog} initial={builderStart(interpreted, clarifications)} submitLabel="Use these limits" busy={busy} onSubmit={submitForm} confirmScenarios={scenarioOpen} scenariosLater={!scenarioOpen && namesScenario} />
          {partError && <span role="alert" className="text-sm font-medium text-fail">{partError}</span>}
          {error && <span role="alert" className="text-sm font-medium text-fail">{error}</span>}
        </div>
      )}
    </Panel>
  )
}

import { Plus, Trash } from '@phosphor-icons/react'
import { useState } from 'react'
import type { CatalogInfo } from '../api'
import { CONFIG_INFO, METRIC_GROUPS, OP_LABEL, SCENARIO_INFO, isConcentration, metricLabel } from '../labels'
import { Button, cx } from '../ui'

export interface FormRequest {
  constraints: { metric: string; operator: string; value: number }[]
  objective?: string
  config_id?: string
  scenario_ids?: string[]
  priority_order?: string[]
  /** Decisions about single open parts of the question, by clause id. */
  clauses?: Record<string, unknown>
}

interface Row { metric: string; operator: string; value: string }

const UNIT: Record<string, string> = { EQI: 'kg PU/d', OCI: 'index', AE: 'kWh/d', PE: 'kWh/d', ME: 'kWh/d', energy_subtotal_AE_PE_ME: 'kWh/d' }
export const unitOf = (m: string) => UNIT[m] || (isConcentration(m) ? 'g/m3' : 'days')

export const inputCls =
  'h-10 w-full min-w-0 rounded-[var(--radius-control)] border border-line-strong bg-surface px-3 text-[15px] text-ink focus:border-accent focus:outline-none'

export function MetricOptions({ catalog, current }: { catalog: CatalogInfo | null; current?: string }) {
  // a limit carried over from an analysis can be on a metric the groups do not list: it is shown as what it is
  const listed = !current || METRIC_GROUPS.some((g) => g.ids.includes(current))
  return (
    <>
      {!listed && <option value={current}>{metricLabel(current, catalog?.metrics)}</option>}
      {METRIC_GROUPS.map((g) => (
        <optgroup key={g.title} label={g.title}>
          {g.ids.map((id) => (
            <option key={id} value={id}>{metricLabel(id, catalog?.metrics)}</option>
          ))}
        </optgroup>
      ))}
    </>
  )
}

/** Structured request builder: every field is explicit, so nothing is inferred from wording. */
export function Builder({ catalog, initial, onSubmit, submitLabel, busy, confirmScenarios, scenariosLater }: {
  catalog: CatalogInfo | null; initial?: Partial<FormRequest>; onSubmit: (f: FormRequest) => void; submitLabel: string; busy?: boolean
  /** The question about which scenarios to use is open, so the choice is sent even when it is all of them. */
  confirmScenarios?: boolean
  /** The question names scenarios: they are shown and confirmed in the next step, so none is offered or sent from here. */
  scenariosLater?: boolean
}) {
  const [rows, setRows] = useState<Row[]>(
    initial?.constraints?.length
      ? initial.constraints.map((c) => ({ metric: c.metric, operator: c.operator, value: String(c.value) }))
      : initial?.constraints
        ? [{ metric: 'viol_days_SNH', operator: '<', value: '' }]
        : [{ metric: 'viol_days_SNH', operator: '<', value: '10' }],
  )
  const [objective, setObjective] = useState(initial?.objective || '')
  const [config, setConfig] = useState(initial?.config_id || 'ref_1min')
  // the scenarios of the data being asked about; the built-in ones only until the catalogue has loaded
  const available: [string, string][] = catalog ? catalog.scenarios.map((s) => [s.id, SCENARIO_INFO[s.id] ?? s.label]) : Object.entries(SCENARIO_INFO)
  // an open question about the scenarios starts with none chosen: a reading that is in doubt is not offered as the answer
  const [picked, setScen] = useState<string[] | null>(confirmScenarios ? [] : initial?.scenario_ids || null)
  const scen = picked ?? available.map(([id]) => id)
  const [priority, setPriority] = useState(initial?.priority_order?.[0] || '')
  const [error, setError] = useState('')

  const update = (i: number, patch: Partial<Row>) => setRows(rows.map((r, k) => (k === i ? { ...r, ...patch } : r)))

  function submit() {
    const cs = rows.filter((r) => r.value.trim() !== '')
    for (const r of cs) {
      if (!Number.isFinite(Number(r.value))) return setError(`"${r.value}" is not a number.`)
    }
    if (!scen.length && !scenariosLater) return setError('Select at least one scenario.')
    setError('')
    onSubmit({
      constraints: cs.map((r) => ({ metric: r.metric, operator: r.operator, value: Number(r.value) })),
      objective: objective || undefined,
      config_id: config,
      scenario_ids: scenariosLater || (scen.length === available.length && !confirmScenarios && !initial?.scenario_ids) ? undefined : scen,
      priority_order: priority ? [priority] : undefined,
    })
  }


  return (
    <div className="grid min-w-0 gap-6" data-testid="builder">
      <div className="grid gap-2">
        <span className="text-sm font-semibold">Limits</span>
        {rows.map((r, i) => (
          <div key={i} className="grid grid-cols-[88px_minmax(0,1fr)_auto_40px] items-center gap-2 border-b border-line pb-2 last-of-type:border-0 sm:grid-cols-[minmax(0,1fr)_88px_120px_64px_40px] sm:border-0 sm:pb-0">
            <select aria-label={`Limit ${i + 1} metric`} className={cx(inputCls, 'col-span-4 sm:col-span-1')} value={r.metric} onChange={(e) => update(i, { metric: e.target.value })}>
              <MetricOptions catalog={catalog} current={r.metric} />
            </select>
            <select aria-label={`Limit ${i + 1} comparison`} className={inputCls} value={r.operator} onChange={(e) => update(i, { operator: e.target.value })}>
              {['<', '<=', '>', '>='].map((o) => (
                <option key={o} value={o}>{OP_LABEL[o]}</option>
              ))}
            </select>
            <input aria-label={`Limit ${i + 1} value`} inputMode="decimal" className={cx(inputCls, 'num')} value={r.value} onChange={(e) => update(i, { value: e.target.value })} />
            <span className="text-sm text-muted">{unitOf(r.metric)}</span>
            <button aria-label={`Remove limit ${i + 1}`} onClick={() => setRows(rows.filter((_, k) => k !== i))} className="grid size-10 place-items-center rounded-[var(--radius-control)] text-muted hover:bg-sunken hover:text-fail">
              <Trash size={18} />
            </button>
          </div>
        ))}
        <button onClick={() => setRows([...rows, { metric: 'viol_days_Ntot', operator: '<', value: '' }])} className="inline-flex w-fit items-center gap-1.5 text-sm font-medium text-accent hover:underline">
          <Plus size={16} weight="bold" /> Add limit
        </button>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <label className="grid min-w-0 gap-2">
          <span className="text-sm font-semibold">Objective (lowest is best)</span>
          <select aria-label="Objective" className={inputCls} value={objective} onChange={(e) => setObjective(e.target.value)}>
            <option value="">None: do not rank</option>
            <MetricOptions catalog={catalog} current={objective} />
          </select>
        </label>
        <label className="grid min-w-0 gap-2">
          <span className="text-sm font-semibold">Evidence configuration</span>
          <select aria-label="Configuration" className={inputCls} value={config} onChange={(e) => setConfig(e.target.value)}>
            {Object.entries(CONFIG_INFO).map(([id, c]) => (
              <option key={id} value={id}>{c.title}{id === 'ref_1min' ? ' (primary)' : ''}</option>
            ))}
          </select>
        </label>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <fieldset className="grid min-w-0 gap-2">
          <legend className="mb-2 text-sm font-semibold">Scenarios</legend>
          {scenariosLater && <p className="text-sm text-muted" data-testid="scenarios-later">Your question names scenarios. You confirm which ones to use in the next step.</p>}
          <div className="flex flex-wrap gap-2">
            {!scenariosLater && available.map(([id, label]) => {
              const on = scen.includes(id)
              return (
                <button
                  key={id}
                  aria-pressed={on}
                  onClick={() => setScen(on ? scen.filter((s) => s !== id) : [...scen, id].sort())}
                  className={cx('rounded-full border px-3 py-1.5 text-sm', on ? 'border-accent bg-accent-soft text-accent-ink' : 'border-line-strong text-muted')}
                >
                  <b className="num font-semibold">{id}</b> {label}
                </button>
              )
            })}
          </div>
        </fieldset>
        <label className="grid min-w-0 gap-2">
          <span className="text-sm font-semibold">Priority if nothing passes (optional)</span>
          <select aria-label="Priority" className={inputCls} value={priority} onChange={(e) => setPriority(e.target.value)}>
            <option value="">No priority</option>
            {rows.map((r) => r.metric).filter((m, i, a) => m.startsWith('viol_days') && a.indexOf(m) === i).map((m) => (
              <option key={m} value={m}>{metricLabel(m)}</option>
            ))}
          </select>
        </label>
      </div>

      {error && <p role="alert" className="text-sm font-medium text-fail">{error}</p>}
      <div>
        <Button onClick={submit} disabled={busy} data-testid="builder-submit">{submitLabel}</Button>
      </div>
    </div>
  )
}

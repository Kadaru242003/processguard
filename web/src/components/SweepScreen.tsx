import { ChartLine } from '@phosphor-icons/react'
import { useEffect, useState } from 'react'
import { api, type ScreenRow, type SweepScreen as Screen } from '../api'
import { Panel, Verdict, cx, shortHash } from '../ui'

/**
 * This analysis's limits and goal screened, in code, against the 21-level aeration sweep. The verified answer above
 * still comes from the three stored runs; this card adds the levels in between, each a simulated result with its
 * JSON pointer into the sweep file. Shows nothing when the deployment has no sweep or the question sets nothing to screen.
 */
export function SweepScreenCard({ id }: { id: string }) {
  const [s, setS] = useState<Screen | null>(null)
  const [all, setAll] = useState(false)
  useEffect(() => {
    api.sweepScreen(id).then(setS).catch(() => setS(null))
  }, [id])
  if (!s || s.status === 'not_ready' || s.status === 'unavailable' || s.status === 'nothing_to_screen') return null
  if (s.status !== 'ready') {
    return (
      <Panel className="grid gap-2 p-5" data-testid="sweep-screen">
        <h3 className="flex items-center gap-2 text-lg font-semibold"><ChartLine size={20} /> Across the 21-level sweep</h3>
        <p className="text-[15px] text-ink-2" data-testid="sweep-screen-message">{s.message}</p>
      </Panel>
    )
  }
  const byId = Object.fromEntries(s.rows.map((r) => [r.level_id, r])) as Record<string, ScreenRow>
  const best = s.best ? byId[s.best] : null
  const lowest = s.lowest_passing ? byId[s.lowest_passing] : null
  const asked = s.asked.filter((a) => a.simulated).map((a) => a.level_id as string)
  const marked = new Set([...asked, s.best, s.lowest_passing].filter(Boolean) as string[])
  const shown = all ? s.rows : s.rows.filter((r) => marked.has(r.level_id) || r.stored_scenario)
  const objLabel = s.metrics.find((m) => m.id === s.objective)?.label

  let headline: string
  if (s.constraints.length && !s.passing?.length) headline = `None of the ${s.levels} sweep levels meets every checked limit.`
  else if (best) headline = `In the sweep, ${best.rendered_level} is the best level that meets every checked limit on ${objLabel?.toLowerCase()}.`
  else if (lowest) headline = `In the sweep, ${lowest.rendered_level} is the lowest aeration that meets every checked limit.`
  else headline = `The sweep has ${s.levels} simulated levels at this configuration.`

  return (
    <Panel className="grid gap-4 p-5" data-testid="sweep-screen">
      <div className="grid gap-1">
        <h3 className="flex items-center gap-2 text-lg font-semibold"><ChartLine size={20} /> Across the 21-level sweep</h3>
        <p className="text-[17px] font-semibold" data-testid="sweep-screen-headline">{headline}</p>
        {s.asked.map((a) => (
          <p key={a.rendered_level} className="text-[15px] text-ink-2" data-testid="sweep-screen-asked">
            {a.simulated
              ? a.stored_scenario
                ? `You asked about ${a.rendered_level}: it is the stored run ${a.stored_scenario}.`
                : `You asked about ${a.rendered_level}: it was not one of the three stored runs, so the verified answer does not use it, but it was simulated in the sweep. Its row is below.`
              : `You asked about ${a.rendered_level}: it was not simulated in the sweep either, so nothing is estimated for it.`}
          </p>
        ))}
        {s.stored_feasible && s.stored_feasible.length === 0 && s.passing && s.passing.length > 0 && (
          <p className="text-[15px] text-ink-2" data-testid="sweep-screen-none-stored">None of the three stored runs meets every checked limit, but levels between them in the sweep do.</p>
        )}
        {s.rendered_passing !== null && s.passing && s.passing.length > 0 && (
          <p className="text-[15px] text-ink-2">Levels meeting every checked limit: <span className="num font-medium text-ink">{s.rendered_passing}</span>.</p>
        )}
        {s.compared_with_stored && (
          <p className="text-[15px] text-ink-2" data-testid="sweep-screen-compare">
            The stored-run answer, {s.compared_with_stored.stored_best}, uses{' '}
            <span className="num font-medium text-ink">{s.compared_with_stored.stored_value}</span>. In the sweep,{' '}
            {byId[s.compared_with_stored.sweep_best]?.rendered_level} uses{' '}
            <span className="num font-medium text-ink">{s.compared_with_stored.sweep_value}</span>,{' '}
            <span className="num font-medium text-ink">{s.compared_with_stored.difference}</span>
            {s.compared_with_stored.percent ? ` (${s.compared_with_stored.percent})` : ''} {s.compared_with_stored.lower_in_sweep ? 'less' : 'more'}.
          </p>
        )}
        {s.other_step && (
          <p className="text-[15px] text-ink-2" data-testid="sweep-screen-other-step">
            At the other timestep ({s.other_step.config_label}), {s.other_step.rendered_level}{' '}
            {s.other_step.meets_all ? 'still meets every checked limit' : 'does not meet every checked limit'}
            {s.other_step.checks.length ? ': ' + s.other_step.checks.map((c) => `${c.observed} against ${c.threshold}`).join(', ') : ''}.
          </p>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[560px] text-sm">
          <thead>
            <tr className="border-b border-line text-left text-xs text-muted">
              <th className="py-2 pr-4 font-semibold">Aeration</th>
              {s.metrics.map((m) => (
                <th key={m.id} className="py-2 pr-4 text-right font-semibold">
                  {m.label}
                  {m.id === s.objective && <span className="ml-1.5 rounded-full border border-accent/25 bg-accent-soft px-1.5 py-px text-[10px] font-semibold uppercase tracking-wide text-accent-ink">goal</span>}
                </th>
              ))}
              {s.constraints.length > 0 && <th className="py-2 text-right font-semibold">Meets every checked limit</th>}
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.level_id} className={cx('border-b border-line last:border-0', marked.has(r.level_id) && 'bg-accent-soft')}>
                <td className="whitespace-nowrap py-2 pr-4 font-medium">
                  <span className="num">{r.rendered_level}</span>
                  {r.stored_scenario && <span className="ml-2 text-xs text-muted">stored run {r.stored_scenario}</span>}
                </td>
                {s.metrics.map((m) => (
                  <td key={m.id} className="num whitespace-nowrap py-2 pr-4 text-right" title={r.json_paths[m.id].join(' + ')}>{r.rendered[m.id]}</td>
                ))}
                {s.constraints.length > 0 && (
                  <td className="py-2 text-right">{r.meets_all !== null && <Verdict verdict={r.meets_all ? 'PASS' : 'FAIL'} size="sm" />}</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button onClick={() => setAll(!all)} className="w-fit text-sm font-medium text-accent hover:underline" data-testid="sweep-screen-toggle">
        {all ? 'Show only the marked levels' : `Show all ${s.levels} levels`}
      </button>
      <p className="text-xs text-muted">
        {s.scope} {s.config_label}. Source: {s.source_file}, SHA-256 <span className="num">{shortHash(s.sha256, 12)}</span>; hover a value for its
        JSON pointer. At 0.75x, 1.00x and 1.25x the sweep matches the stored runs on every screened metric (largest relative difference{' '}
        <span className="num">{s.agreement_worst}</span>). Offline: <span className="num">python3.11 tools/sweep_screen.py</span> on this analysis's evidence bundle.
      </p>
    </Panel>
  )
}

import { ChartLine } from '@phosphor-icons/react'
import { useEffect, useState } from 'react'
import { api, type Sweep, type SweepRow } from '../api'
import { Panel, cx, shortHash } from '../ui'

/* Small multiples of the sweep with one shared hover (as in Grafana's shared crosshair). Positions are drawn from the
   backend's raw values; every label shown is the backend's own rendered string, so nothing is formatted here. */
const CHART_COLS = ['AE', 'viol_days_SNH', 'viol_days_Ntot']

function SweepCharts({ rows, columns }: { rows: SweepRow[]; columns: { id: string; label: string; unit: string }[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const cols = CHART_COLS.map((id) => columns.find((c) => c.id === id)).filter((c): c is { id: string; label: string; unit: string } => !!c)
  if (cols.length === 0 || rows.length < 2) return null
  const W = 320, H = 132, L = 40, R = 8, T = 10, B = 22
  const x = (i: number) => L + (i * (W - L - R)) / (rows.length - 1)
  const shown = hover ?? rows.findIndex((r) => r.stored_scenario === 'S100')
  return (
    <div className="grid gap-3" data-testid="sweep-charts">
      <div className="grid gap-3 md:grid-cols-3">
        {cols.map((c) => {
          const vals = rows.map((r) => r.values[c.id])
          const lo = Math.min(...vals), hi = Math.max(...vals)
          const y = (v: number) => T + (hi === lo ? 0.5 : (hi - v) / (hi - lo)) * (H - T - B)
          const hiRow = rows[vals.indexOf(hi)], loRow = rows[vals.indexOf(lo)]
          // SVG path geometry from the raw values; nothing here is a number shown to the reader
          const path = vals.map((v, i) => `${i ? 'L' : 'M'}${x(i)},${y(v)}`).join(' ')
          const cur = shown >= 0 ? rows[shown] : null
          return (
            <figure key={c.id} className="grid gap-2 rounded-[var(--radius-panel)] border border-line bg-surface p-4">
              <figcaption className="flex items-baseline justify-between gap-3">
                <span className="text-[13px] font-semibold text-ink">{c.label} <span className="font-normal text-muted">({c.unit})</span></span>
                {cur && <span className="num whitespace-nowrap text-[13px] text-ink-2"><span className="text-muted">{cur.rendered_level}</span> {cur.rendered[c.id]}</span>}
              </figcaption>
              <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full overflow-visible" role="img" aria-label={`${c.label} across the ${rows.length} sweep levels, from ${loRow.rendered[c.id]} to ${hiRow.rendered[c.id]} ${c.unit}`} onMouseLeave={() => setHover(null)}>
                <line x1={L} x2={W - R} y1={y(hi)} y2={y(hi)} className="stroke-line" strokeDasharray="2 3" />
                <line x1={L} x2={W - R} y1={y(lo)} y2={y(lo)} className="stroke-line" strokeDasharray="2 3" />
                <text x={L - 6} y={y(hi) + 3} textAnchor="end" className="num fill-muted text-[9px]">{hiRow.rendered[c.id]}</text>
                <text x={L - 6} y={y(lo) + 3} textAnchor="end" className="num fill-muted text-[9px]">{loRow.rendered[c.id]}</text>
                {shown >= 0 && <line x1={x(shown)} x2={x(shown)} y1={T - 4} y2={H - B} className="stroke-accent/40" />}
                <path d={path} fill="none" className="stroke-accent/35" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
                {vals.map((v, i) => <circle key={i} cx={x(i)} cy={y(v)} r={2.2} className="fill-accent" />)}
                {rows.map((r, i) =>
                  r.stored_scenario ? <circle key={r.level_id} cx={x(i)} cy={y(vals[i])} r={3.5} className="fill-surface stroke-ink" strokeWidth={1.5} /> : null,
                )}
                {shown >= 0 && <circle cx={x(shown)} cy={y(vals[shown])} r={4} className="fill-accent" />}
                {rows.map((r, i) =>
                  r.stored_scenario || i === 0 || i === rows.length - 1 ? (
                    <text key={r.level_id} x={x(i)} y={H - 6} textAnchor={i === 0 ? 'start' : i === rows.length - 1 ? 'end' : 'middle'} className={r.stored_scenario ? 'fill-ink-2 text-[9px] font-semibold' : 'fill-muted text-[9px]'}>
                      {r.stored_scenario ?? r.rendered_level}
                    </text>
                  ) : null,
                )}
                {rows.map((r, i) => (
                  <rect key={r.level_id} x={x(i) - (W - L - R) / (rows.length - 1) / 2} y={0} width={(W - L - R) / (rows.length - 1)} height={H - B + 4} fill="transparent" onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} tabIndex={-1}>
                    <title>{`${r.rendered_level}${r.stored_scenario ? ` (stored run ${r.stored_scenario})` : ''}: ${r.rendered[c.id]} ${c.unit}`}</title>
                  </rect>
                ))}
              </svg>
            </figure>
          )
        })}
      </div>
      <p className="text-xs text-muted">
        Hover a chart to read one level in all three. Each dot is a simulated level; open circles are the three stored runs (S075, S100, S125). The faint line only links neighbouring levels: nothing between two dots was simulated or estimated.
      </p>
    </div>
  )
}

/** The 21-level aeration sweep table. Each analysis page also screens its own limits against it (SweepScreen.tsx). Shows nothing until the deployment has the sweep file. */
export function SweepPanel() {
  const [sweep, setSweep] = useState<Sweep | null>(null)
  useEffect(() => {
    api.sweep().then(setSweep).catch(() => setSweep(null))
  }, [])
  if (!sweep || sweep.status !== 'ready') return null

  const energy = sweep.columns.find((c) => c.id === 'AE')
  const max = energy ? Math.max(...sweep.rows.map((r) => r.values.AE)) : 0
  return (
    <section className="grid gap-4" data-testid="sweep-panel">
      <div className="grid gap-1">
        <h2 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
          <ChartLine size={22} /> Beyond the three stored runs: {sweep.levels} aeration levels
        </h2>
        <p className="max-w-[78ch] text-ink-2">{sweep.note}</p>
      </div>
      <SweepCharts rows={sweep.rows} columns={sweep.columns} />
      <Panel className="overflow-x-auto p-0">
        <table className="w-full min-w-[760px] text-sm">
          <thead>
            <tr className="border-b border-line text-left text-xs text-muted">
              <th className="px-4 py-2.5 font-semibold">Aeration</th>
              {sweep.columns.map((c) => (
                <th key={c.id} className="px-4 py-2.5 text-right font-semibold">
                  {c.label} <span className="font-normal">({c.unit})</span>
                </th>
              ))}
              <th className="px-4 py-2.5 text-right font-semibold">OCI change at 15 min</th>
            </tr>
          </thead>
          <tbody>
            {sweep.rows.map((r) => (
              <tr key={r.level_id} className={cx('border-b border-line last:border-0', r.stored_scenario && 'bg-accent-soft')}>
                <td className="px-4 py-2 font-medium">
                  <span className="num">{r.rendered_level}</span>
                  {r.stored_scenario && <span className="ml-2 text-xs font-semibold text-accent-ink">stored run {r.stored_scenario}</span>}
                </td>
                {sweep.columns.map((c) => (
                  <td key={c.id} className="num px-4 py-2 text-right">
                    {c.id === 'AE' && max > 0 && (
                      <span aria-hidden className="mr-2 inline-block h-1.5 rounded-full bg-accent/50 align-middle" style={{ width: `${(48 * r.values.AE) / max}px` }} />
                    )}
                    {r.rendered[c.id]}
                  </td>
                ))}
                <td className="num px-4 py-2 text-right text-muted">{r.timestep_oci_change ?? 'not run'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      <p className="text-xs text-muted">
        Shaded rows are the three stored runs the verified answer comes from. Source: data/grid/grid_results.json, SHA-256{' '}
        <span className="num">{shortHash(sweep.sha256, 12)}</span>. Simulation only: OCI is a BSM2 index and aeration energy is
        modeled, not metered.
      </p>
    </section>
  )
}

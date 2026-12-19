import { ChartLine } from '@phosphor-icons/react'
import { useEffect, useState } from 'react'
import { api, type Sweep } from '../api'
import { Panel, cx, shortHash } from '../ui'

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
                      <span aria-hidden className="mr-2 inline-block h-1.5 rounded-full bg-accent/50 align-middle" style={{ width: `${Math.round((48 * r.values.AE) / max)}px` }} />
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

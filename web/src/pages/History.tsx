import { ClockCounterClockwise, Database } from '@phosphor-icons/react'
import { useEffect, useState } from 'react'
import type { Nav } from '../App'
import { api, type Health, type Summary } from '../api'
import { OUTCOME_INFO, metricLabel } from '../labels'
import { Panel, cx } from '../ui'

const TONE: Record<string, string> = {
  INFEASIBLE: 'text-fail', FEASIBLE_UNIQUE: 'text-pass', FEASIBLE_BEST: 'text-pass', FEASIBLE_TIE: 'text-pass', FEASIBLE_NO_OBJECTIVE: 'text-pass',
}

const STATE_LABEL: Record<string, string> = {
  AWAITING_CLARIFICATION: 'Asks a question first',
  FAILED: 'Failed',
  VALIDATED: 'Waiting for review',
}

export function HistoryPage({ nav, health }: { nav: Nav; health: Health | null }) {
  const [items, setItems] = useState<Summary[] | null>(null)
  useEffect(() => {
    api.recent(50).then((r) => setItems(r.analyses)).catch(() => setItems([]))
  }, [])
  const p = health?.persistence
  return (
    <div className="grid gap-6 pt-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="grid gap-1">
          <h1 className="text-3xl font-semibold tracking-tight">History</h1>
          <p className="text-ink-2">Every analysis, with its events and frozen claims, is stored in SQLite.</p>
        </div>
        {p && (
          <div className={cx('grid gap-1 rounded-[var(--radius-panel)] border px-4 py-3 text-sm', p.mode === 'durable' ? 'border-pass-line bg-pass-soft' : 'border-sens-line bg-sens-soft')} data-testid="storage-detail">
            <span className={cx('inline-flex items-center gap-1.5 font-semibold', p.mode === 'durable' ? 'text-pass' : 'text-sens')}>
              <Database size={16} weight="bold" /> Storage is {p.mode}
            </span>
            <span className="text-ink-2">
              {p.mode === 'durable' ? 'History survives restarts of this server.' : `History may be lost on restart: ${p.reasons.join('; ') || 'no persistent volume'}.`}
            </span>
            <span className="num text-xs text-muted">server boots recorded: {p.boots}</span>
          </div>
        )}
      </div>
      {items === null ? (
        <div className="h-48 rounded-[var(--radius-panel)] bg-surface" />
      ) : items.length === 0 ? (
        <Panel className="grid place-items-center gap-2 p-12 text-center">
          <ClockCounterClockwise size={32} className="text-muted" />
          <p className="font-medium">No analyses yet</p>
          <button onClick={() => nav('/')} className="text-sm font-medium text-accent hover:underline">Start one from the home page</button>
        </Panel>
      ) : (
        <Panel className="overflow-hidden" data-testid="history-list">
          <ul className="divide-y divide-line">
            {items.map((a) => (
              <li key={a.id}>
                <button onClick={() => nav(`/a/${a.id}`)} className="grid w-full gap-1 px-5 py-3.5 text-left hover:bg-sunken sm:grid-cols-[minmax(0,1fr)_200px_170px] sm:items-center sm:gap-4">
                  <span className="grid min-w-0 gap-0.5">
                    <span className="truncate text-[15px] font-medium">
                      {a.text || `Builder: ${(a.request?.constraints || []).map((c) => metricLabel(c.metric)).join(', ') || 'comparison'}`}
                    </span>
                    <span className="num text-xs text-muted">{a.id}</span>
                  </span>
                  <span className={cx('text-[13px] font-semibold', TONE[a.outcome?.cls || ''] || 'text-ink-2')} title={a.outcome?.cls || a.state}>{a.outcome ? (OUTCOME_INFO[a.outcome.cls]?.label ?? a.outcome.cls) : (STATE_LABEL[a.state] ?? a.state)}</span>
                  <span className="num text-[13px] text-muted sm:text-right">{a.created_at.replace('T', ' ').slice(0, 19)}</span>
                </button>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  )
}

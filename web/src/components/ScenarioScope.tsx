import { ArrowsClockwise, Play } from '@phosphor-icons/react'
import { useState } from 'react'
import type { ScenarioScope } from '../api'
import { Button, cx } from '../ui'

/**
 * The exact scenarios an answer would be computed on. Nothing has run yet, and the server runs nothing before this set is
 * confirmed. Changing the set only asks the server to show the new one: that one then needs its own confirmation.
 */
export function ScenarioConfirm({ scope, labels, busy, error, onSelect, onConfirm, signIn, extra }: {
  scope: ScenarioScope; labels: Record<string, string>; busy: boolean; error: string
  onSelect: (ids: string[]) => void; onConfirm: () => void; extra?: React.ReactNode
  /** Shown in place of the buttons while this browser may not confirm. */
  signIn?: React.ReactNode
}) {
  const [picked, setPicked] = useState<string[]>(scope.included)
  const changed = picked.length !== scope.included.length || picked.some((s) => !scope.included.includes(s))
  const unsure = scope.included.length === 0
  const toggle = (id: string) => setPicked(scope.available.filter((s) => (s === id ? !picked.includes(s) : picked.includes(s))))
  const list = (ids: string[]) => (ids.length ? <span className="num font-semibold">{ids.join(', ')}</span> : <span className="text-muted">None</span>)

  return (
    <section className="grid gap-4" data-testid="scenario-scope" data-status={scope.status} aria-label="Scenarios to use">
      <p className="text-[15px]" data-testid="scope-text">{scope.text}</p>
      <dl className="grid gap-x-4 gap-y-1 text-[15px] sm:grid-cols-[150px_minmax(0,1fr)] sm:gap-y-3">
        <dt className="text-muted">Included</dt>
        <dd data-testid="scope-included">{unsure ? <span className="text-muted">Not decided yet</span> : list(scope.included)}</dd>
        <dt className="text-muted">Left out</dt>
        <dd data-testid="scope-excluded">{unsure ? <span className="text-muted">Not decided yet</span> : list(scope.excluded)}</dd>
        {scope.unresolved.length > 0 && (
          <>
            <dt className="text-sens">Not certain</dt>
            <dd data-testid="scope-unresolved">{list(scope.unresolved)}</dd>
          </>
        )}
        <dt className="text-muted">Will compute</dt>
        <dd className="font-medium" data-testid="scope-reading">{scope.reading}</dd>
      </dl>
      <p className="text-sm text-ink-2">If that is not what you meant, change the question. Confirming agrees to the scenarios and to this reading.</p>
      {!signIn && <fieldset className="grid gap-2">
        <legend className="mb-2 text-sm font-semibold">{unsure ? 'Choose the scenarios to use' : 'Change the scenarios'}</legend>
        <div className="flex flex-wrap gap-2">
          {scope.available.map((id) => (
            <button
              key={id}
              aria-pressed={picked.includes(id)}
              disabled={busy}
              data-testid={`scope-pick-${id}`}
              onClick={() => toggle(id)}
              className={cx('rounded-full border px-3 py-1.5 text-sm', picked.includes(id) ? 'border-accent bg-accent-soft text-accent-ink' : 'border-line-strong text-muted')}
            >
              <b className="num font-semibold">{id}</b> {labels[id]}
            </button>
          ))}
        </div>
      </fieldset>}
      {signIn || <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
        {changed || unsure ? (
          <Button onClick={() => onSelect(picked)} disabled={busy || picked.length === 0} data-testid="scope-select">
            <ArrowsClockwise size={16} /> Use these scenarios
          </Button>
        ) : (
          <Button onClick={onConfirm} disabled={busy} data-testid="confirm-run">
            <Play size={16} weight="fill" /> Confirm {scope.included.join(', ')} and run
          </Button>
        )}
        {extra}
        {error && <span role="alert" className="text-sm font-medium text-fail">{error}</span>}
      </div>}
    </section>
  )
}

import { ArrowRight, Compass, Terminal } from '@phosphor-icons/react'
import { useState } from 'react'
import type { Nav } from '../App'
import { ApiError } from '../api'
import { SweepPanel } from '../components/Sweep'
import { TOUR, runTourStep } from '../tour'
import { Button, Panel } from '../ui'

export function TourPage({ nav }: { nav: Nav }) {
  const [busy, setBusy] = useState<number | null>(null)
  const [error, setError] = useState('')

  async function go(i: number) {
    setBusy(i)
    setError('')
    try {
      await runTourStep(i, nav)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
      setBusy(null)
    }
  }

  return (
    <div className="grid gap-8 pt-8 sm:pt-10" data-testid="tour-page">
      <div className="grid gap-3">
        <span className="inline-flex w-fit items-center gap-2 rounded-full border border-line px-3 py-1 text-sm font-medium text-ink-2">
          <Compass size={16} weight="bold" /> Judge tour, about two minutes
        </span>
        <h1 className="max-w-[28ch] text-balance text-[30px] font-semibold leading-[1.1] tracking-[-0.02em] sm:text-[36px]">
          Six questions, each built to break a promise. Watch it hold.
        </h1>
        <p className="max-w-[68ch] text-[17px] leading-relaxed text-ink-2">
          Each check starts at once. Some of them stop to ask you something before anything is computed: a condition to leave out, which
          scenarios to use, or which energy you mean. That is part of the check. The answer page tells you what to look for and takes you to the next one.
        </p>
        <div>
          <Button onClick={() => go(0)} disabled={busy !== null} data-testid="tour-start">
            Start the tour <ArrowRight size={16} weight="bold" />
          </Button>
        </div>
        {error && <p role="alert" className="text-sm font-medium text-fail">{error}</p>}
      </div>

      <ol className="grid gap-3">
        {TOUR.map((t, i) => (
          <li key={t.title}>
            <Panel className="grid gap-2 p-5 md:grid-cols-[1fr_auto] md:items-center md:gap-6" data-testid={`tour-step-${i + 1}`}>
              <div className="grid gap-1.5">
                <span className="text-xs font-semibold uppercase tracking-wide text-accent-ink">Check {i + 1}: {t.promise}</span>
                <h2 className="text-[17px] font-semibold">{t.title}</h2>
                <p className="text-[15px] italic leading-relaxed text-ink-2">"{t.question}"</p>
                <p className="text-sm leading-relaxed text-muted"><b className="font-semibold text-ink-2">Look for:</b> {t.lookFor}</p>
              </div>
              <div>
                <Button variant="secondary" onClick={() => go(i)} disabled={busy !== null} data-testid={`tour-run-${i + 1}`}>
                  {busy === i ? 'Starting' : `Run check ${i + 1}`}
                </Button>
              </div>
            </Panel>
          </li>
        ))}
      </ol>

      <Panel className="grid gap-2 p-5">
        <h2 className="flex items-center gap-2 text-[17px] font-semibold"><Terminal size={18} /> The same six checks, offline</h2>
        <p className="text-sm text-ink-2">
          From a clone of the repository, <span className="num">python3.11 tools/try_it.py</span> runs these six questions
          through the full pipeline with no network, no model and no key, using only the Python standard library.
        </p>
      </Panel>

      <SweepPanel />
    </div>
  )
}

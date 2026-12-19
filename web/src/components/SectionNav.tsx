import { useEffect, useRef, useState } from 'react'
import { cx } from '../ui'

/** In-page navigation for a finished analysis, in the manner of Stripe's and Linear's detail pages: every section stays
 * on the page (nothing of the evidence trail is hidden behind a tab), and the bar jumps to it and shows where you are.
 * Sections are found by the data-testid each panel already carries, so this adds no ids to the results components. */
const SECTIONS: { id: string; label: string; testids: string[] }[] = [
  { id: 'answer', label: 'Answer', testids: ['outcome-banner', 'rejected'] },
  { id: 'limits', label: 'Your limits', testids: ['constraint-matrix'] },
  { id: 'robustness', label: 'Robustness', testids: ['sensitivity-panel'] },
  { id: 'explanation', label: 'Explanation', testids: ['explanation', 'fallback'] },
  { id: 'sweep', label: 'Sweep', testids: ['sweep-screen'] },
  { id: 'metrics', label: 'All metrics', testids: ['metrics-table'] },
  { id: 'verifier', label: 'Verifier', testids: ['verification'] },
  { id: 'trace', label: 'Trace', testids: ['trace'] },
]
const OFFSET = 132 // sticky header (64 px) + this bar + a little air

const find = (testids: string[]) => testids.map((t) => document.querySelector<HTMLElement>(`[data-testid="${t}"]`)).find((e) => !!e) || null
// On wide screens the verifier and the trace sit in the sticky side column, always in view, so the bar leaves them out.
const inSideColumn = (el: HTMLElement) => window.matchMedia('(min-width: 1280px)').matches && !!el.closest('aside')

export function SectionNav() {
  const [present, setPresent] = useState<string[]>([])
  const [active, setActive] = useState('answer')
  const lock = useRef(0) // while a jump is scrolling, the clicked section stays marked

  // Panels appear as data arrives (the sweep card loads on its own), so watch the page for them.
  useEffect(() => {
    const scan = () => {
      const ids = SECTIONS.filter((s) => { const el = find(s.testids); return !!el && !inSideColumn(el) }).map((s) => s.id)
      setPresent((p) => (p.join() === ids.join() ? p : ids))
    }
    scan()
    const mo = new MutationObserver(scan)
    mo.observe(document.querySelector('main') || document.body, { childList: true, subtree: true })
    window.addEventListener('resize', scan)
    return () => { mo.disconnect(); window.removeEventListener('resize', scan) }
  }, [])

  useEffect(() => {
    const onScroll = () => {
      if (Date.now() < lock.current) return
      let cur = present[0] || 'answer'
      for (const id of present) {
        const el = find(SECTIONS.find((s) => s.id === id)!.testids)
        if (el && el.getBoundingClientRect().top - OFFSET - 8 <= 0) cur = id
      }
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) cur = present[present.length - 1] || cur
      setActive(cur)
    }
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [present])

  if (present.length < 3) return null
  const go = (id: string) => {
    const el = find(SECTIONS.find((s) => s.id === id)!.testids)
    if (!el) return
    setActive(id)
    lock.current = Date.now() + 900
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - OFFSET + 16, behavior: reduce ? 'auto' : 'smooth' })
  }
  return (
    <nav aria-label="Sections of this analysis" data-testid="section-nav" className="sticky top-16 z-10 -mx-4 min-w-0 border-b border-line bg-canvas/90 px-4 backdrop-blur sm:-mx-6 sm:px-6">
      <ol className="flex gap-1 overflow-x-auto py-2 [scrollbar-width:none]">
        {SECTIONS.filter((s) => present.includes(s.id)).map((s) => (
          <li key={s.id} className="shrink-0">
            <button
              onClick={() => go(s.id)}
              aria-current={active === s.id ? 'location' : undefined}
              className={cx(
                'whitespace-nowrap rounded-full px-3 py-1.5 text-[13px] font-medium transition-colors',
                active === s.id ? 'bg-surface text-ink shadow-[0_0_0_1px_var(--color-line)]' : 'text-muted hover:text-ink',
              )}
            >
              {s.label}
            </button>
          </li>
        ))}
      </ol>
    </nav>
  )
}

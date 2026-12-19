import { CheckCircle, Warning, XCircle } from '@phosphor-icons/react'
import type { ButtonHTMLAttributes, ReactNode } from 'react'

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(' ')
}

export function Panel({ children, className, ...rest }: { children: ReactNode; className?: string } & Record<string, unknown>) {
  return (
    <section className={cx('rounded-[var(--radius-panel)] border border-line bg-surface', className)} {...rest}>
      {children}
    </section>
  )
}

export function Button({ variant = 'primary', className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' }) {
  return (
    <button
      {...rest}
      className={cx(
        'inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-[var(--radius-control)] px-4 h-10 text-[15px] font-medium transition-[transform,background-color,border-color] duration-150 active:translate-y-px disabled:opacity-50 disabled:pointer-events-none',
        variant === 'primary' && 'bg-accent text-on-accent hover:bg-accent-ink',
        variant === 'secondary' && 'border border-line-strong bg-surface text-ink hover:border-ink-2',
        variant === 'ghost' && 'text-accent hover:bg-accent-soft',
        className,
      )}
    >
      {children}
    </button>
  )
}

/** PASS/FAIL label. `verdict` always comes from the backend's unrounded comparison. */
export function Verdict({ verdict, size = 'md' }: { verdict: 'PASS' | 'FAIL'; size?: 'sm' | 'md' | 'lg' }) {
  const pass = verdict === 'PASS'
  const Icon = pass ? CheckCircle : XCircle
  return (
    <span
      data-verdict={verdict}
      className={cx(
        'inline-flex items-center gap-1 rounded-full border font-semibold tracking-wide',
        pass ? 'border-pass-line bg-pass-soft text-pass' : 'border-fail-line bg-fail-soft text-fail',
        size === 'sm' && 'px-2 py-0.5 text-[11px]',
        size === 'md' && 'px-2.5 py-0.5 text-xs',
        size === 'lg' && 'px-3 py-1 text-sm',
      )}
    >
      <Icon weight="fill" size={size === 'lg' ? 16 : 13} />
      {verdict}
    </span>
  )
}

export function SensTag({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-sens-line bg-sens-soft px-2.5 py-0.5 text-xs font-semibold text-sens">
      <Warning weight="fill" size={13} />
      {children}
    </span>
  )
}

export function Tag({ children, tone = 'plain', className }: { children: ReactNode; tone?: 'plain' | 'accent'; className?: string }) {
  return (
    <span
      className={cx(
        'inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium',
        tone === 'plain' ? 'border-line bg-sunken text-ink-2' : 'border-accent/25 bg-accent-soft text-accent-ink',
        className,
      )}
    >
      {children}
    </span>
  )
}

export function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cx('num text-[13px]', className)}>{children}</span>
}

/** Highlights source spans inside the user's request text (shows exactly what the parser read). */
export function SpanHighlight({ text, spans }: { text: string; spans: { span: string; tone: 'accent' | 'warn' | 'muted' }[] }) {
  const marks: { start: number; end: number; tone: string }[] = []
  for (const s of spans) {
    if (!s.span) continue
    const i = text.toLowerCase().indexOf(s.span.toLowerCase())
    if (i >= 0 && !marks.some((m) => i < m.end && m.start < i + s.span.length)) marks.push({ start: i, end: i + s.span.length, tone: s.tone })
  }
  marks.sort((a, b) => a.start - b.start)
  const out: ReactNode[] = []
  let pos = 0
  marks.forEach((m, k) => {
    if (m.start > pos) out.push(text.slice(pos, m.start))
    out.push(
      <mark
        key={k}
        className={cx(
          'rounded px-0.5 text-inherit',
          m.tone === 'accent' && 'bg-accent-soft underline decoration-accent decoration-2 underline-offset-4',
          m.tone === 'warn' && 'bg-sens-soft underline decoration-sens decoration-2 underline-offset-4',
          m.tone === 'muted' && 'bg-sunken',
        )}
      >
        {text.slice(m.start, m.end)}
      </mark>,
    )
    pos = m.end
  })
  if (pos < text.length) out.push(text.slice(pos))
  return <>{out}</>
}

export function shortHash(h: string | null | undefined, n = 8) {
  return h ? h.slice(0, n) : ''
}

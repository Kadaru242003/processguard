import { ArrowRight, Prohibit, Question } from '@phosphor-icons/react'
import type { Interpreted, RequestDict } from '../api'
import { configInfo, CONFIG_ORIGIN_LABEL, OP_LABEL, UNSUPPORTED_LABEL, configOrigin, limitWords, metricLabel, unitOf } from '../labels'
import { SpanHighlight, Tag } from '../ui'

const ORIGIN: Record<string, string> = { text: 'from your words', clarification: 'from your answer', form: 'from the builder' }

/** "What will run": the structured request, shown before anything executes. */
export function ParsedRequest({ text, interp, request, compact, uploaded, scenariosBelow, scopeText }: { text: string; interp: Interpreted | null; request: RequestDict | null; compact?: boolean; uploaded?: boolean; scenariosBelow?: boolean; scopeText?: string }) {
  if (!interp) return null
  const spans = [
    ...interp.constraints.map((c) => ({ span: c.source_span || '', tone: 'accent' as const })),
    ...(interp.objective ? [{ span: interp.objective.source_span, tone: 'accent' as const }] : []),
    ...interp.clarifications.map((c) => ({ span: c.source_span || '', tone: 'warn' as const })),
    ...interp.unsupported.map((u) => ({ span: u.source_span, tone: 'warn' as const })),
  ]
  // Once there is a request, it is what is shown: the very limits and goal that are computed. The reading only says where each came from.
  const cs = request
    ? request.constraints.map((c) => ({ ...c, origin: interp.constraints.find((x) => x.metric === c.metric && x.operator === c.operator && x.value === c.value)?.origin }))
    : interp.constraints
  const goal = request ? request.objective : interp.objective
  return (
    <div className="grid gap-4" data-testid="parsed-request">
      {text && !compact && (
        <blockquote className="rounded-[var(--radius-control)] border border-line bg-sunken px-4 py-3 text-[17px] leading-relaxed text-ink">
          <SpanHighlight text={text} spans={spans} />
        </blockquote>
      )}
      <dl className="grid gap-x-4 gap-y-1 text-[15px] sm:grid-cols-[150px_minmax(0,1fr)] sm:gap-y-3 [&>dt:not(:first-child)]:mt-2 sm:[&>dt:not(:first-child)]:mt-0">
        <dt className="text-muted">Limits</dt>
        <dd className="grid gap-1.5">
          {cs.length === 0 && <span className="text-muted">None</span>}
          {cs.map((c, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2" data-testid="parsed-constraint">
              <span className="font-medium">{metricLabel(c.metric)}</span>
              <span className="num rounded-[6px] bg-accent-soft px-2 py-0.5 font-semibold text-accent-ink">
                {OP_LABEL[c.operator]} {c.value} {unitOf(c.metric)}
              </span>
              <span className="text-xs text-muted">{ORIGIN[c.origin || 'text']}</span>
            </div>
          ))}
        </dd>
        <dt className="text-muted">Objective</dt>
        <dd data-testid="parsed-objective">
          {goal ? <span className="font-medium">Minimize {metricLabel(goal.metric).toLowerCase()}</span> : <span className="text-muted">None (scenarios are not ranked)</span>}
        </dd>
        <dt className="text-muted">Configuration</dt>
        <dd>
          {configInfo(request?.config_id || interp.config_id || 'ref_1min', uploaded).title}
          <span className="block text-xs text-muted" data-testid="config-origin">{CONFIG_ORIGIN_LABEL[configOrigin(request, interp)]}</span>
        </dd>
        {!scenariosBelow && (
          <>
            <dt className="text-muted">Scenarios</dt>
            <dd className={scopeText ? '' : 'num'} data-testid="parsed-scenarios">{scopeText ? `${scopeText} You confirm them before anything runs.` : (request?.scenario_ids || interp.scenario_ids)?.join(', ') || 'All'}</dd>
          </>
        )}
        {(request?.priority_order?.length || interp.priority_order?.length) ? (
          <>
            <dt className="text-muted">Priority</dt>
            <dd>{metricLabel((request?.priority_order || interp.priority_order || [])[0])} first</dd>
          </>
        ) : null}
      </dl>
      {interp.clarifications.length > 0 && (
        <div className="grid gap-2">
          {interp.clarifications.map((c, i) => (
            <div key={i} className="flex items-start gap-2 rounded-[var(--radius-control)] border border-sens-line bg-sens-soft px-3 py-2 text-sm text-sens">
              <Question size={18} weight="bold" className="mt-0.5 shrink-0" />
              <span><b>Will ask first:</b> {c.question}{c.source_span ? <> (about "<i>{c.source_span}</i>")</> : null}</span>
            </div>
          ))}
        </div>
      )}
      {(request?.clauses || []).length > 0 && (
        <ul className="grid gap-1.5 text-sm" data-testid="parsed-clauses">
          {request!.clauses!.map((c, i) => (
            <li key={i} className={c.status === 'excluded' ? 'font-medium text-sens' : 'text-ink-2'}>
              {c.status === 'excluded' ? 'Left out, so the answer will be partial: ' : c.status === 'unused' ? 'Read as background, not used: ' : 'Settled in the builder: '}<q>{c.text}</q>{c.detail && <> as <span className="num">{limitWords(c.detail)}</span></>}
            </li>
          ))}
        </ul>
      )}
      {interp.unsupported.length > 0 && (
        <div className="grid gap-2">
          {interp.unsupported.map((u, i) => (
            <div key={i} className="flex items-start gap-2 rounded-[var(--radius-control)] border border-line bg-sunken px-3 py-2 text-sm text-ink-2">
              <Prohibit size={18} weight="bold" className="mt-0.5 shrink-0 text-fail" />
              <span>
                <Tag className="mr-1.5">{UNSUPPORTED_LABEL[u.code] || u.code}</Tag>"{u.source_span}" <ArrowRight size={12} className="inline" /> {u.explanation}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

import { CaretLeft, FileText, PencilSimple, Play, ShieldWarning } from '@phosphor-icons/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Nav } from '../App'
import { ApiError, TERMINAL, api, streamEvents, type CatalogInfo, type PgEvent, type Report, type State, type Summary } from '../api'
import type { FormRequest } from '../components/Builder'
import { ClarifyCard } from '../components/Clarify'
import { ParsedRequest } from '../components/Parsed'
import { ConstraintMatrix, Explanation, MetricsTable, OutcomeBanner, ProvenanceDrawer, RejectedView, SensitivityPanel, VerificationCard } from '../components/Results'
import { StageRail, TracePanel, stageStatuses } from '../components/Trace'
import { CONFIG_INFO, CONFIG_ORIGIN_LABEL } from '../labels'
import { Button, Panel, cx, shortHash } from '../ui'

export function AnalysisPage({ id, catalog, nav }: { id: string; catalog: CatalogInfo | null; nav: Nav }) {
  const [summary, setSummary] = useState<Summary | null>(null)
  const [report, setReport] = useState<Report | null>(null)
  const [events, setEvents] = useState<PgEvent[]>([])
  const [live, setLive] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notFound, setNotFound] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [showMd, setShowMd] = useState(false)
  const lastSeq = useRef(0)
  const stop = useRef<(() => void) | null>(null)

  const refresh = useCallback(async () => {
    try {
      const s = await api.get(id)
      setSummary(s)
      if (TERMINAL.includes(s.state)) setReport(await api.report(id))
      return s
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setNotFound(true)
      return null
    }
  }, [id])

  /** Open (or resume) the SSE stream from the last seen sequence number. */
  const listen = useCallback(() => {
    stop.current?.()
    setLive(true)
    stop.current = streamEvents(
      id,
      lastSeq.current,
      (e) => {
        if (e.seq <= lastSeq.current) return
        lastSeq.current = e.seq
        setEvents((prev) => [...prev, e])
        if (e.type === 'state.changed') setSummary((s) => (s ? { ...s, state: e.payload.to as State } : s))
      },
      async () => {
        setLive(false)
        await refresh()
      },
    )
  }, [id, refresh])

  useEffect(() => {
    refresh().then((s) => s && listen())
    return () => stop.current?.()
  }, [refresh, listen])

  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try {
      await fn()
      listen()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  async function editInBuilder() {
    if (!summary?.request) return
    const r = summary.request
    const form: FormRequest = {
      constraints: r.constraints,
      objective: r.objective?.metric,
      config_id: r.config_id,
      scenario_ids: r.scenario_ids,
      priority_order: r.priority_order.length ? r.priority_order : undefined,
    }
    sessionStorage.setItem('pg-builder-prefill', JSON.stringify(form))
    nav('/?mode=build')
  }

  const claims = report?.claims || []
  const openClaim = useCallback((cid: string) => setOpenId(cid), [])
  const stages = useMemo(() => stageStatuses(events, summary?.state, !!summary?.review_before_run), [events, summary])

  if (notFound) {
    return (
      <Panel className="mt-10 grid gap-3 p-8">
        <h1 className="text-2xl font-semibold">Analysis not found</h1>
        <p className="text-ink-2">It may have been created on another server or with ephemeral storage that has since been reset.</p>
        <div><Button variant="secondary" onClick={() => nav('/')}>Back to start</Button></div>
      </Panel>
    )
  }
  if (!summary) return <Skeleton />

  const st = summary.state
  const awaitingReview = st === 'VALIDATED' && summary.review_before_run && !summary.confirmed
  return (
    <div className="grid gap-6 pt-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <button onClick={() => nav('/')} className="inline-flex items-center gap-1 text-sm font-medium text-ink-2 hover:text-ink">
          <CaretLeft size={14} weight="bold" /> New analysis
        </button>
        <div className="flex flex-wrap items-center gap-3 text-[13px] text-muted">
          <span className="num" data-testid="analysis-id">{summary.id}</span>
          <span>Catalog <span className="num">{shortHash(summary.catalog_sha256)}</span></span>
          {summary.bundle_sha256 && <span>Evidence bundle <span className="num">{shortHash(summary.bundle_sha256)}</span></span>}
          <span className={cx('num rounded-full border px-2.5 py-0.5 font-semibold', TERMINAL.includes(st) ? 'border-line text-ink-2' : 'border-accent/30 bg-accent-soft text-accent-ink')} data-testid="state">{st}</span>
        </div>
      </div>

      <Panel className="grid gap-4 p-5">
        <div className="grid gap-1">
          <span className="text-[13px] text-muted">{summary.text ? 'Your question' : 'Structured request from the builder'}</span>
          {summary.text && <p className="text-[19px] font-medium leading-snug">{summary.text}</p>}
        </div>
        <StageRail stages={stages} />
      </Panel>

      <div className="grid grid-cols-12 items-start gap-6">
        <div className="col-span-12 grid gap-6 xl:col-span-8">
          {(st === 'RECEIVED' || st === 'INTERPRETING' || st === 'EXECUTING_TOOLS' || st === 'OUTCOME_DECIDED' || st === 'EXPLAINING' || st === 'VERIFYING' || st === 'REPAIRING' || (st === 'VALIDATED' && !awaitingReview)) && (
            <Panel className="grid gap-3 p-6" data-testid="running">
              <h2 className="text-lg font-semibold">Running</h2>
              <p className="text-ink-2">Each stage appears in the execution trace as it is written to the store.</p>
              <div className="grid gap-2">
                {[0, 1, 2].map((i) => <div key={i} className="live-dot h-4 rounded bg-sunken" style={{ width: `${90 - i * 18}%` }} />)}
              </div>
            </Panel>
          )}

          {st === 'AWAITING_CLARIFICATION' && (
            <ClarifyCard
              text={summary.text}
              clarifications={summary.clarifications}
              catalog={catalog}
              busy={busy}
              error={error}
              onSubmit={(answers) => act(() => api.clarify(id, answers))}
            />
          )}

          {awaitingReview && (
            <Panel className="enter grid gap-5 border-2 border-accent/40 p-6" data-testid="review">
              <header className="grid gap-1">
                <h2 className="text-xl font-semibold">Review before run</h2>
                <p className="text-[15px] text-ink-2">This is exactly what will be computed. Highlighted words show where each value came from. Nothing has run yet.</p>
              </header>
              <ParsedRequest text={summary.text} interp={summary.interpreted} request={summary.request} />
              <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
                <Button onClick={() => act(() => api.confirm(id))} disabled={busy} data-testid="confirm-run">
                  <Play size={16} weight="fill" /> Run this analysis
                </Button>
                <Button variant="secondary" onClick={editInBuilder} disabled={busy} data-testid="edit-request">
                  <PencilSimple size={16} /> Edit in builder
                </Button>
                {error && <span role="alert" className="text-sm font-medium text-fail">{error}</span>}
              </div>
            </Panel>
          )}

          {st === 'REJECTED_UNSUPPORTED' && report && <RejectedView report={report} />}

          {st === 'FAILED' && (
            <Panel className="grid gap-2 border-2 border-fail-line p-6" data-testid="failed">
              <h2 className="text-xl font-semibold text-fail">The analysis failed</h2>
              <p className="num text-sm">{summary.error?.code}</p>
              <p className="text-ink-2">{summary.error?.message}</p>
            </Panel>
          )}

          {(st === 'COMPLETED' || st === 'COMPLETED_FALLBACK') && report?.outcome && (
            <>
              <OutcomeBanner report={report} claims={claims} openClaim={openClaim} />
              <ConstraintMatrix report={report} claims={claims} openClaim={openClaim} />
              <SensitivityPanel report={report} claims={claims} openClaim={openClaim} />
              {st === 'COMPLETED' && report.explanation_tokens && (
                <Explanation sections={report.explanation_tokens} claims={claims} openClaim={openClaim} verification={report.verification} />
              )}
              {st === 'COMPLETED_FALLBACK' && (
                <Panel className="grid gap-3 border-2 border-sens-line p-6" data-testid="fallback">
                  <h3 className="flex items-center gap-2 text-lg font-semibold text-sens"><ShieldWarning size={22} weight="fill" /> Explanation withheld</h3>
                  <p className="text-ink-2">
                    The written explanation did not pass the verifier, so it is not shown. The results above and the deterministic report below come straight from code.
                  </p>
                  <pre className="max-h-[480px] overflow-auto whitespace-pre-wrap rounded-[var(--radius-control)] bg-sunken p-4 text-[13px] leading-relaxed">{report.final_report_md}</pre>
                </Panel>
              )}
              <MetricsTable report={report} claims={claims} openClaim={openClaim} />
              <Panel className="grid gap-3 p-5">
                <button onClick={() => setShowMd(!showMd)} className="inline-flex w-fit items-center gap-2 text-sm font-medium text-accent hover:underline">
                  <FileText size={16} /> {showMd ? 'Hide' : 'Show'} the deterministic report (no model involved)
                </button>
                {showMd && <pre className="max-h-[520px] overflow-auto whitespace-pre-wrap rounded-[var(--radius-control)] bg-sunken p-4 text-[13px] leading-relaxed" data-testid="deterministic-report">{report.deterministic_report_md}</pre>}
              </Panel>
            </>
          )}
        </div>

        <aside className="col-span-12 grid gap-6 xl:sticky xl:top-[88px] xl:col-span-4">
          <TracePanel events={events} live={live} configId={summary.request?.config_id} />
          {report && <VerificationCard report={report} />}
          {report?.request && (
            <Panel className="grid gap-2 p-5 text-[13px] text-ink-2">
              <span className="font-semibold text-ink">Run facts</span>
              <span>Configuration: {CONFIG_INFO[report.request.config_id].title}</span>
              <span data-testid="runfacts-config-origin">Configuration source: {CONFIG_ORIGIN_LABEL[report.request.config_origin || 'unrecorded']}</span>
              <span>Claims frozen: <b className="num">{claims.length}</b></span>
              <span>Model: {summary.provider} ({summary.model})</span>
            </Panel>
          )}
        </aside>
      </div>
      <ProvenanceDrawer claim={claims.find((c) => c.claim_id === openId) || null} onClose={() => setOpenId(null)} configId={report?.request?.config_id} configOrigin={report?.request?.config_origin} />
    </div>
  )
}

function Skeleton() {
  return (
    <div className="grid gap-6 pt-6" aria-busy="true">
      <div className="h-24 rounded-[var(--radius-panel)] bg-surface" />
      <div className="grid grid-cols-12 gap-6">
        <div className="col-span-8 h-[420px] rounded-[var(--radius-panel)] bg-surface" />
        <div className="col-span-4 h-[420px] rounded-[var(--radius-panel)] bg-surface" />
      </div>
    </div>
  )
}

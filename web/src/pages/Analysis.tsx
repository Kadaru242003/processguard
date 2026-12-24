import { CaretLeft, Copy, DownloadSimple, FileArrowUp, FileText, PencilSimple, Play, SealCheck, ShieldWarning } from '@phosphor-icons/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Nav } from '../App'
import { ApiError, TERMINAL, api, streamEvents, type CatalogInfo, type DatasetInfo, type PgEvent, type Report, type State, type StreamStatus, type Summary } from '../api'
import { FRAMED } from '../frame'
import type { FormRequest } from '../components/Builder'
import { ClarifyCard } from '../components/Clarify'
import { ParsedRequest } from '../components/Parsed'
import { ConstraintMatrix, Explanation, MetricsTable, OutcomeBanner, ProvenanceDrawer, RejectedView, SensitivityPanel, VerificationCard } from '../components/Results'
import { ScenarioConfirm } from '../components/ScenarioScope'
import { SignIn } from '../components/SignIn'
import { SectionNav } from '../components/SectionNav'
import { SweepScreenCard } from '../components/SweepScreen'
import { StageRail, TracePanel, stageStatuses } from '../components/Trace'
import { CONFIG_ORIGIN_LABEL, configInfo, modelSourceLabel } from '../labels'
import { TOUR, runTourStep, tourStepFor } from '../tour'
import { Button, Panel, cx, shortHash } from '../ui'

export function AnalysisPage({ id, catalog, nav }: { id: string; catalog: CatalogInfo | null; nav: Nav }) {
  const [summary, setSummary] = useState<Summary | null>(null)
  const [report, setReport] = useState<Report | null>(null)
  const [events, setEvents] = useState<PgEvent[]>([])
  const [live, setLive] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notFound, setNotFound] = useState(false)
  const [link, setLink] = useState<StreamStatus>('live')
  const gone = useRef(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [showMd, setShowMd] = useState(false)
  const [early, setEarly] = useState<Report | null>(null)
  const lastSeq = useRef(0)
  const stop = useRef<(() => void) | null>(null)
  const [dataset, setDataset] = useState<DatasetInfo | null>(null)
  const datasetId = summary?.dataset?.id
  useEffect(() => {
    if (!datasetId) return
    api.dataset(datasetId).then(setDataset).catch(() => setDataset(null))
  }, [datasetId])
  /** For an analysis of uploaded results, the builder and clarifications offer the upload's scenarios, not the built-in ones. */
  const scopeCatalog = useMemo<CatalogInfo | null>(() => {
    if (!summary?.dataset) return catalog
    if (!catalog || !dataset) return catalog
    return { ...catalog, scenarios: dataset.scenarios.map((s) => ({ ...s, kla: [] })),
      configs: catalog.configs.filter((c) => c.id === 'ref_1min' || c.id === 'ref_15min'),
      metrics: catalog.metrics.filter((m) => dataset.metrics.includes(m.id)) }
  }, [catalog, dataset, summary?.dataset])

  /** Reads what is stored now. A connection that fails is tried again a few times, then the page says so instead of waiting for ever. */
  const refresh = useCallback(async () => {
    for (const pause of [0, 700, 2000, 5000]) {
      if (pause) await new Promise((done) => window.setTimeout(done, pause))
      if (gone.current) return null
      try {
        const s = await api.get(id)
        const r = TERMINAL.includes(s.state) ? await api.report(id) : null
        if (gone.current) return null
        if (r) setReport(r)
        setSummary(s)
        return s
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) { setNotFound(true); return null }
        if (e instanceof ApiError && e.status < 500 && e.status !== 429) break
        setLink('reconnecting')
      }
    }
    setLink('lost')
    return null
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
        if (await refresh()) setLink('live')
      },
      (s) => {
        setLink(s)
        setLive(s === 'live')
      },
    )
  }, [id, refresh])

  /** Show what is stored, then follow it. Opening the page, "Check again" and a network that comes back all do this; it only reads. */
  const resume = useCallback(async () => {
    if (!(await refresh()) || gone.current) return
    setLink('live')
    listen()
  }, [refresh, listen])

  useEffect(() => {
    gone.current = false
    void resume()
    return () => { gone.current = true; stop.current?.() }
  }, [resume])

  useEffect(() => {
    if (link !== 'lost') return
    window.addEventListener('online', resume)
    return () => window.removeEventListener('online', resume)
  }, [link, resume])

  /**
   * Show the decided answer while the explanation is still being written and verified.
   * The outcome and its claims are frozen before EXPLAINING, so nothing shown here can change;
   * the written explanation appears only after the verifier passes it.
   */
  const state = summary?.state
  useEffect(() => {
    if (!state || !EARLY_STATES.includes(state) || early) return
    let gone = false
    Promise.all([api.get(id), api.claims(id)])
      .then(([s, c]) => {
        if (!gone && s.outcome && c.claims.length) {
          setEarly({ ...s, claims: c.claims, explanation_tokens: null, deterministic_report_md: '', final_report_md: '' })
        }
      })
      .catch(() => undefined)
    return () => { gone = true }
  }, [state, id, early])

  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try {
      await fn()
      listen()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
      // what this page shows may be out of date, or its sign-in may be gone: show what waits now
      if (e instanceof ApiError && [401, 403, 409].includes(e.status)) await refresh()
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
      // what was shown for confirmation, never the reader's own guess: with none decided, none is chosen in the builder
      scenario_ids: summary.scenario_scope?.included,
      priority_order: r.priority_order.length ? r.priority_order : undefined,
    }
    sessionStorage.setItem('pg-builder-prefill', JSON.stringify(form))
    nav('/?mode=build')
  }

  const claims = report?.claims || early?.claims || []
  const openClaim = useCallback((cid: string) => setOpenId(cid), [])
  const stages = useMemo(() => stageStatuses(events, summary?.state, !!summary?.review_before_run), [events, summary])

  if (notFound) {
    return (
      <Panel className="mt-10 grid gap-3 p-8">
        <h1 className="text-2xl font-semibold">{FRAMED ? 'This analysis cannot be shown inside another site' : 'Analysis not found'}</h1>
        <p className="text-ink-2">{FRAMED ? 'An analysis belongs to your browser session, and your browser does not send that session here. Open the full app with the button at the top and ask again.' : 'It may have been created on another server or with ephemeral storage that has since been reset.'}</p>
        <div><Button variant="secondary" onClick={() => nav('/')}>Back to start</Button></div>
      </Panel>
    )
  }
  const lost = link !== 'live' && (
    <div role="status" className="flex flex-wrap items-center gap-3 rounded-[var(--radius-panel)] border border-sens-line bg-sens-soft px-4 py-3 text-[15px] text-ink" data-testid="connection" data-status={link}>
      <span>{link === 'lost' ? 'The connection to the server was lost. The analysis itself was not started again; what the server has stored can be read when it is reachable.' : 'The connection was interrupted. Reconnecting to the same analysis.'}</span>
      {link === 'lost' && <Button variant="secondary" onClick={() => void resume()} data-testid="connection-retry">Check again</Button>}
    </div>
  )
  if (!summary) return <div className="grid gap-4 pt-6">{lost}<Skeleton /></div>

  const st = summary.state
  const scope = st === 'VALIDATED' && !summary.confirmed ? summary.scenario_scope : null
  const awaitingReview = st === 'VALIDATED' && !summary.confirmed && (summary.review_before_run || !!scope)
  const signIn = (extra: React.ReactNode) => summary.sign_in_required && (
    <SignIn busy={busy} error={error} onSignIn={(key) => act(() => api.signIn(key).then(refresh))} extra={extra} />
  )
  const edit = !summary.dataset && (
    <Button variant="secondary" onClick={editInBuilder} disabled={busy} data-testid="edit-request">
      <PencilSimple size={16} /> Edit in builder
    </Button>
  )
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 pt-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <button onClick={() => nav(summary.dataset ? '/upload' : '/')} className="inline-flex items-center gap-1 text-sm font-medium text-ink-2 hover:text-ink">
          <CaretLeft size={14} weight="bold" /> {summary.dataset ? 'Your results' : 'New analysis'}
        </button>
        <div className="flex flex-wrap items-center gap-3 text-[13px] text-muted">
          <span className="num" data-testid="analysis-id">{summary.id}</span>
          <span title={summary.catalog_sha256}>{summary.dataset ? 'Your file' : 'Catalog'} <span className="num">{shortHash(summary.catalog_sha256)}</span></span>
          {summary.bundle_sha256 && <span>Evidence bundle <span className="num">{shortHash(summary.bundle_sha256)}</span></span>}
          {summary.dataset ? (
            <span className="rounded-full border border-sens-line bg-sens-soft px-2.5 py-0.5 font-medium text-sens" title="Every value on this page comes from the simulation results you uploaded, used as given and not checked by ProcessGuard. None is a measurement from a real plant." data-testid="simulation-label">Your uploaded simulation, not plant data</span>
          ) : (
            <span className="rounded-full border border-line bg-sunken px-2.5 py-0.5 font-medium text-ink-2" title="Every value on this page comes from stored BSM2 simulation runs. None is a measurement from a real plant." data-testid="simulation-label">Simulated (BSM2), not plant data</span>
          )}
          <span className={cx('num rounded-full border px-2.5 py-0.5 font-semibold', TERMINAL.includes(st) ? 'border-line text-ink-2' : 'border-accent/30 bg-accent-soft text-accent-ink')} data-testid="state">{st}</span>
        </div>
      </div>

      {(!TERMINAL.includes(st) || !report) && lost}

      <TourBanner id={id} done={TERMINAL.includes(st) || st === 'AWAITING_CLARIFICATION' || awaitingReview} nav={nav} />

      {summary.dataset && (
        <div className="flex gap-3 rounded-[var(--radius-panel)] border border-sens-line bg-sens-soft px-4 py-3 text-[15px] text-ink" data-testid="upload-notice">
          <FileArrowUp size={20} className="mt-0.5 shrink-0 text-sens" />
          <p>
            This answer screens <b>your uploaded simulation results</b>{dataset ? ` (${dataset.scenarios.map((s) => s.id).join(', ')})` : ''}. Every value is used as your file gives it and was not checked by ProcessGuard.
            {dataset && (dataset.limits_basis === 'bsm2' ? ' Violation results use the BSM2 benchmark limits, as your file declares.' : ' Violation results use the limits your file declares, which are not the BSM2 limits.')}
            {' '}Simulation only, not for operating a real plant.
          </p>
        </div>
      )}

      <Panel className="grid gap-4 p-5">
        <div className="grid gap-1">
          <span className="text-[13px] text-muted">{summary.text ? 'Your question' : 'Structured request from the builder'}</span>
          {summary.text && <p className="text-[19px] font-medium leading-snug">{summary.text}</p>}
        </div>
        <StageRail stages={stages} />
      </Panel>

      {TERMINAL.includes(st) && (report?.outcome || st === 'REJECTED_UNSUPPORTED') && <SectionNav key={st} />}

      <div className="grid items-start gap-6 xl:grid-cols-12">
        <div className="grid min-w-0 gap-6 xl:col-span-8">
          {(st === 'RECEIVED' || st === 'INTERPRETING' || st === 'EXECUTING_TOOLS' || st === 'OUTCOME_DECIDED' || st === 'EXPLAINING' || st === 'VERIFYING' || st === 'REPAIRING' || (st === 'VALIDATED' && !awaitingReview)) && !(early && EARLY_STATES.includes(st)) && (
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
              interpreted={summary.interpreted}
              catalog={scopeCatalog}
              busy={busy}
              error={error}
              onSubmit={(answers) => act(() => api.clarify(id, answers))}
            />
          )}

          {awaitingReview && (
            <Panel className="enter grid gap-5 border-2 border-accent/40 p-6" data-testid="review">
              <header className="grid gap-1">
                <h2 className="text-xl font-semibold">{scope ? 'Confirm the scenarios and the reading before anything runs' : 'Review before run'}</h2>
                <p className="text-[15px] text-ink-2">
                  {scope ? 'Only the scenarios you confirm here are used, and none that is left out can be the answer. ' : 'This is exactly what will be computed. '}
                  Highlighted words show where each value came from. Nothing has run yet.
                </p>
              </header>
              <ParsedRequest text={summary.text} interp={summary.interpreted} request={summary.request} scenariosBelow={!!scope} uploaded={Boolean(summary.dataset)} />
              {scope ? (
                <ScenarioConfirm
                  key={scope.token}
                  scope={scope}
                  labels={Object.fromEntries((scopeCatalog?.scenarios || []).map((s) => [s.id, s.label]))}
                  busy={busy}
                  error={error}
                  onSelect={(ids) => act(() => api.selectScenarios(id, ids, scope.token).then(refresh))}
                  onConfirm={() => act(() => api.confirm(id, scope.token, scope))}
                  signIn={signIn(edit)}
                  extra={edit}
                />
              ) : signIn(edit) || (
                <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
                  <Button onClick={() => act(() => api.confirm(id, summary.confirm_token))} disabled={busy} data-testid="confirm-run">
                    <Play size={16} weight="fill" /> Run this analysis
                  </Button>
                  {edit}
                  {error && <span role="alert" className="text-sm font-medium text-fail">{error}</span>}
                </div>
              )}
            </Panel>
          )}

          {st === 'REJECTED_UNSUPPORTED' && report && <RejectedView report={report} />}
          {st === 'REJECTED_UNSUPPORTED' && report && !summary.dataset && <SweepScreenCard id={id} />}

          {st === 'FAILED' && (
            <Panel className="grid gap-2 border-2 border-fail-line p-6" data-testid="failed">
              <h2 className="text-xl font-semibold text-fail">The analysis failed</h2>
              <p className="num text-sm">{summary.error?.code}</p>
              <p className="text-ink-2">{summary.error?.message}</p>
            </Panel>
          )}

          {early?.outcome && EARLY_STATES.includes(st) && (
            <>
              <OutcomeBanner report={early} claims={claims} openClaim={openClaim} />
              <Panel className="grid gap-2 border border-accent/30 p-5" data-testid="explaining">
                <h3 className="text-base font-semibold">Writing the explanation</h3>
                <p className="text-[15px] text-ink-2">
                  The answer above is final: it was decided in code and its claims are frozen. The written explanation appears only after the verifier passes it.
                </p>
                <div className="live-dot h-3 w-2/3 rounded bg-sunken" />
              </Panel>
              <ConstraintMatrix report={early} claims={claims} openClaim={openClaim} />
              <SensitivityPanel report={early} claims={claims} openClaim={openClaim} />
            </>
          )}

          {(st === 'COMPLETED' || st === 'COMPLETED_FALLBACK') && report?.outcome && (
            <>
              <OutcomeBanner report={report} claims={claims} openClaim={openClaim} />
              <ConstraintMatrix report={report} claims={claims} openClaim={openClaim} />
              <SensitivityPanel report={report} claims={claims} openClaim={openClaim} />
              {st === 'COMPLETED' && report.explanation_tokens && (
                <Explanation sections={report.explanation_tokens} claims={claims} openClaim={openClaim} verification={report.verification} writer={summary.model_usage?.explain} />
              )}
              {st === 'COMPLETED_FALLBACK' && (
                <Panel className="grid gap-3 border-2 border-sens-line p-6" data-testid="fallback">
                  <h3 className="flex items-center gap-2 text-lg font-semibold text-sens"><ShieldWarning size={22} weight="fill" /> {report.verification ? 'The AI explanation was not accepted as a whole' : 'No AI explanation for this answer'}</h3>
                  <p className="text-ink-2">
                    {report.verification ? 'The written explanation did not pass the verifier as a whole, so it is not shown as written. ' : ''}{report.explanation_parts ? 'A checked explanation is shown below, and each section says who wrote it. ' : ''}The results above come straight from code and do not depend on it.
                  </p>
                  {!report.explanation_parts && <pre className="max-h-[480px] overflow-auto whitespace-pre-wrap rounded-[var(--radius-control)] bg-sunken p-4 text-[13px] leading-relaxed">{report.final_report_md}</pre>}
                </Panel>
              )}
              {st === 'COMPLETED_FALLBACK' && report.explanation_parts && (
                <Explanation sections={report.explanation_parts.sections} kept={report.explanation_parts.kept} note={report.explanation_parts.note} claims={claims} openClaim={openClaim} verification={null} />
              )}
              {!summary.dataset && <SweepScreenCard id={id} />}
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

        <aside className="grid min-w-0 gap-6 xl:sticky xl:top-[140px] xl:col-span-4">
          <TracePanel events={events} live={live} configId={summary.request?.config_id} />
          {report && <VerificationCard report={report} />}
          {summary.bundle_sha256 && TERMINAL.includes(st) && <CheckYourself id={summary.id} bundleSha={summary.bundle_sha256} />}
          {report?.request && (
            <Panel className="grid gap-2 p-5 text-[13px] text-ink-2">
              <span className="font-semibold text-ink">Run facts</span>
              <span>Configuration: {configInfo(report.request.config_id, Boolean(report.dataset)).title}</span>
              <span data-testid="runfacts-config-origin">Configuration source: {CONFIG_ORIGIN_LABEL[report.request.config_origin || 'unrecorded']}</span>
              <span>Claims frozen: <b className="num">{claims.length}</b></span>
              {(['interpret', 'explain'] as const).map((st) => {
                const m = modelSourceLabel(st, summary.model_usage?.[st])
                return (
                  <span key={st} data-testid={`model-usage-${st}`} data-source={summary.model_usage?.[st]?.source ?? 'unrecorded'}>
                    {st === 'interpret' ? 'Interpretation' : 'Explanation'}:{' '}
                    <b className={cx('font-semibold', m.tone === 'pass' ? 'text-pass' : m.tone === 'sens' ? 'text-sens' : 'text-ink')}>{m.text}</b>
                  </span>
                )
              })}
              {summary.usage && (
                <span data-testid="runfacts-cost">
                  Estimated model cost: <b className="num font-semibold text-ink">{summary.usage.rendered_cost}</b>
                  {summary.usage.model_calls > 0 && <> ({summary.usage.model_calls} call{summary.usage.model_calls === 1 ? '' : 's'}, {summary.usage.rendered_tokens} tokens{summary.usage.accepted_calls !== undefined && summary.usage.accepted_calls < summary.usage.model_calls && <>; {summary.usage.accepted_calls} usable, {summary.usage.model_calls - summary.usage.accepted_calls} refused or failed</>})</>}
                  {(summary.usage.cached_replies ?? 0) > 0 && <>; {summary.usage.cached_replies} earlier model {summary.usage.cached_replies === 1 ? 'reply' : 'replies'} reused, paid for before</>}
                </span>
              )}
            </Panel>
          )}
        </aside>
      </div>
      <ProvenanceDrawer claim={claims.find((c) => c.claim_id === openId) || null} onClose={() => setOpenId(null)} configId={report?.request?.config_id} configOrigin={report?.request?.config_origin} uploaded={Boolean(summary?.dataset)} />
    </div>
  )
}

const EARLY_STATES: State[] = ['EXPLAINING', 'VERIFYING', 'REPAIRING']

function Skeleton() {
  return (
    <div className="grid gap-6 pt-6" aria-busy="true">
      <div className="live-dot h-24 rounded-[var(--radius-panel)] border border-line bg-surface" />
      <div className="grid gap-6 xl:grid-cols-12">
        <div className="live-dot h-[420px] rounded-[var(--radius-panel)] border border-line bg-surface xl:col-span-8" />
        <div className="live-dot hidden h-[420px] rounded-[var(--radius-panel)] border border-line bg-surface xl:col-span-4 xl:block" />
      </div>
    </div>
  )
}

/** Shown only on an analysis started from the judge tour in this tab: what to look for, then the next check. */
function TourBanner({ id, done, nav }: { id: string; done: boolean; nav: Nav }) {
  const step = tourStepFor(id)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (step === null) return null
  const t = TOUR[step]
  const last = step === TOUR.length - 1
  async function next() {
    setBusy(true)
    setError('')
    try {
      await runTourStep(step! + 1, nav)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
      setBusy(false)
    }
  }
  return (
    <Panel className="grid gap-3 border-accent bg-accent-soft p-5 md:grid-cols-[1fr_auto] md:items-center" data-testid="tour-banner">
      <div className="grid gap-1">
        <span className="text-xs font-semibold uppercase tracking-wide text-accent-ink">
          Judge tour, check {step + 1} of {TOUR.length}: {t.title}
        </span>
        <p className="text-[15px] leading-relaxed text-ink"><b className="font-semibold">Look for:</b> {t.lookFor}</p>
        {!done && <p className="text-sm text-muted">The answer is still running. It appears below as each stage finishes.</p>}
        {error && <p role="alert" className="text-sm font-medium text-fail">{error}</p>}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" onClick={() => nav('/tour')}>All checks</Button>
        {!last ? (
          <Button onClick={next} disabled={busy} data-testid="tour-next">
            {busy ? 'Starting' : `Next: check ${step + 2}`}
          </Button>
        ) : (
          <Button onClick={() => nav('/tour')} data-testid="tour-finish">Finish the tour</Button>
        )}
      </div>
    </Panel>
  )
}

/** Anyone can re-check a finished answer offline with this repository: download the evidence bundle and run the
 * verifier tool. It recomputes the outcome and claims from the stored evidence and re-runs V1 to V11, no model and no
 * server involved. */
function CheckYourself({ id, bundleSha }: { id: string; bundleSha: string }) {
  const file = `processguard-${id}.json`
  const cmd = `python3 tools/verify_bundle.py ${file} --expect ${shortHash(bundleSha)}`
  const [copied, setCopied] = useState(false)
  async function copy() {
    try {
      await navigator.clipboard.writeText(cmd)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }
  return (
    <Panel className="grid gap-3 p-5 text-[13px] text-ink-2" data-testid="check-yourself">
      <span className="flex items-center gap-2 font-semibold text-ink"><SealCheck size={16} weight="fill" className="text-accent" /> Check this answer yourself</span>
      <span>Download the evidence bundle and run one command in a copy of the repository. It recomputes the outcome and every claim from the stored simulation results, reads every value back from its source file and re-runs the verifier. No model and no server are involved.</span>
      <a href={`/api/analyses/${id}/bundle`} download={file} className="inline-flex w-fit items-center gap-2 font-medium text-accent hover:underline" data-testid="download-bundle">
        <DownloadSimple size={16} /> Download evidence bundle
      </a>
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-2">
        <code className="num block overflow-x-auto whitespace-pre rounded-[var(--radius-control)] bg-sunken px-3 py-2 text-[12px] text-ink" data-testid="verify-command">{cmd}</code>
        <button onClick={copy} className="inline-flex items-center gap-1 rounded-[var(--radius-control)] border border-line px-2 py-1.5 text-[12px] font-medium hover:bg-sunken" aria-label="Copy the command">
          <Copy size={14} /> {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
    </Panel>
  )
}

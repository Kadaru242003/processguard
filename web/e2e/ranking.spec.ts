import { expect, test, type APIRequestContext } from '@playwright/test'
import { signIn } from './fixtures'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Claim, Report } from '../src/api'
import { comparisonTradeoffs, metricsTableNote, MetricsTable, requestedRanking } from '../src/components/Results'

// Phase 2A (Dec 21): the All metrics table shows a ranking only for the quantity the question asked to rank, like the
// deterministic report. These tests need no browser: each question runs on the real Python API that the config starts
// (rules-only reader, no model), and the table is rendered to HTML from the API's own report and claims.

const TERMINAL = ['COMPLETED', 'COMPLETED_FALLBACK', 'REJECTED_UNSUPPORTED', 'FAILED', 'AWAITING_CLARIFICATION']

async function analyse(request: APIRequestContext, text: string): Promise<{ report: Report; claims: Claim[] }> {
  const origin = `http://127.0.0.1:${process.env.PG_E2E_PORT ?? 8799}`
  const headers = await signIn(request, origin)
  const created = await (await request.post('/api/analyses', { data: { text, review_before_run: false } })).json()
  let state = created.state
  let confirmed = false
  for (let i = 0; i < 100 && !TERMINAL.includes(state); i++) {
    await new Promise((r) => setTimeout(r, 100))
    const now = await (await request.get(`/api/analyses/${created.id}`, { headers })).json()
    state = now.state
    if (now.scenario_scope && !confirmed) {   // the question names scenarios: nothing runs before they are confirmed
      confirmed = true
      expect(now.outcome, text).toBeNull()
      const scope = now.scenario_scope
      const ok = await request.post(`/api/analyses/${created.id}/confirm`, { data: { scenario_ids: scope.included, token: scope.token }, headers })
      expect(ok.status(), text).toBe(202)
    }
  }
  expect(state, text).toBe('COMPLETED')
  const report = (await (await request.get(`/api/analyses/${created.id}/report?format=json`)).json()) as Report & { claims: Claim[] }
  return { report, claims: report.claims }
}

function table(report: Report, claims: Claim[]) {
  return renderToStaticMarkup(createElement(MetricsTable, { report, claims, openClaim: () => {} }))
}

const count = (html: string, re: RegExp) => (html.match(re) || []).length
const LOWEST_BUTTON = /data-testid="lowest-(?!header")[^"]+"/g
const LOWEST_HEADER = /data-testid="lowest-header"/g
const HIGHLIGHT = /data-lowest="true"/g

function expectNoRanking(html: string, report: Report, claims: Claim[], label: string) {
  expect(count(html, LOWEST_HEADER), label).toBe(0)
  expect(count(html, LOWEST_BUTTON), label).toBe(0)
  expect(count(html, HIGHLIGHT), label).toBe(0)
  expect(html, label).not.toContain('>Lowest<')
  expect(html, label).toContain('data-ranked="none"')
  expect(metricsTableNote(report), label).toContain('Nothing is ranked here')
  // every metric value is still shown, with its claim
  for (const c of claims.filter((x) => x.type === 'metric_value')) expect(html, label).toContain(`>${c.rendered}</button>`)
  // the engine still computed rankings; the table just does not show them
  expect(claims.some((c) => c.type === 'ranking'), label).toBe(true)
  expect(requestedRanking(report, claims), label).toBeUndefined()
}

test('lookup: no Lowest column, no lowest buttons, no highlighted value', async ({ request }) => {
  const { report, claims } = await analyse(request, 'What is the flow-weighted mean ammonia concentration and the methane production for S075 and S125?')
  expect(report.request!.objective).toBeNull()
  expectNoRanking(table(report, claims), report, claims, 'lookup')
})

test('lookup of several metrics: the named metrics are not ranked either', async ({ request }) => {
  const { report, claims } = await analyse(request, 'Show the EQI, OCI and aeration energy of S075 and S125.')
  expect(report.request!.objective).toBeNull()
  const html = table(report, claims)
  expectNoRanking(html, report, claims, 'multi lookup')
  for (const m of ['EQI', 'OCI', 'AE']) expect(html).not.toContain(`lowest-${m}`)
})

test('limits without a goal: no ranking', async ({ request }) => {
  const { report, claims } = await analyse(request, 'Keep ammonia violations under 10 days.')
  expect(report.request!.objective).toBeNull()
  expect(report.request!.constraints.length).toBe(1)
  expectNoRanking(table(report, claims), report, claims, 'limits only')
})

test('explicit goal: only its row shows the ranking', async ({ request }) => {
  const { report, claims } = await analyse(request, 'Among S100 and S125, which has lower OCI?')
  const html = table(report, claims)
  expect(html).toContain('data-ranked="OCI"')
  expect(count(html, LOWEST_HEADER)).toBe(1)
  expect(count(html, LOWEST_BUTTON)).toBe(1)
  expect(html).toMatch(/data-testid="lowest-OCI" data-verdict="best"[^>]*>S100</)
  expect(count(html, HIGHLIGHT)).toBe(1)
  expect(metricsTableNote(report)).toContain('Only operating cost index')
  expect(metricsTableNote(report)).toContain('among the scenarios shown')
  // the bounded comparison's trade-off warning still reads the other rankings: S125 is better on ammonia violation time
  const t = comparisonTradeoffs(report.outcome!.comparison!, claims)
  expect(t.map((x) => [x.metric, x.better])).toContainEqual(['viol_days_SNH', 'S125'])
})

test('explicit goal with an exact tie: Tie, and no highlighted winner', async ({ request }) => {
  const { report, claims } = await analyse(request, 'Among S100 and S125, which has lower mixing energy?')
  const html = table(report, claims)
  expect(count(html, LOWEST_BUTTON)).toBe(1)
  expect(html).toMatch(/data-testid="lowest-ME" data-verdict="tie"[^>]*>Tie</)
  expect(count(html, HIGHLIGHT)).toBe(0)
})

test('explicit goal with a difference below materiality: no winner', async ({ request }) => {
  const { report, claims } = await analyse(request, 'Among S100 and S125, which has lower pumping energy?')
  const html = table(report, claims)
  expect(count(html, LOWEST_BUTTON)).toBe(1)
  expect(html).toMatch(/data-testid="lowest-PE" data-verdict="immaterial"[^>]*>No material difference</)
  expect(count(html, HIGHLIGHT)).toBe(0)
})

test('goal with limits: the ranking scope matches the report (all scenarios, before the limits)', async ({ request }) => {
  const { report, claims } = await analyse(request, 'Keep total nitrogen violations under 300 days and minimize aeration energy.')
  expect(report.outcome!.cls).toBe('FEASIBLE_BEST')
  const html = table(report, claims)
  expect(count(html, LOWEST_BUTTON)).toBe(1)
  expect(html).toContain('data-testid="lowest-AE"')
  expect(metricsTableNote(report)).toContain('before any limit is applied')
  expect((report as Report & { deterministic_report_md: string }).deterministic_report_md).toContain('before any limit is applied')
})

import { expect, test, type Page } from '@playwright/test'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

const SHOTS = join(process.cwd(), '..', 'docs', 'screenshots')

async function runDemo(page: Page, id: 'A' | 'B' | 'C', review = true) {
  await page.goto('/')
  if (!review) await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId(`run-demo-${id}`).click()
  await expect(page).toHaveURL(/\/a\/an_[0-9a-f]{16}$/)
}

async function confirmReview(page: Page) {
  await expect(page.getByTestId('review')).toBeVisible()
  await expect(page.getByTestId('trace-status')).toHaveText(/Idle/)
  await page.getByTestId('confirm-run').click()
}

async function traceTypes(page: Page) {
  return page.getByTestId('trace-event').evaluateAll((els) => els.map((e) => e.getAttribute('data-type')))
}

test('Demo A: infeasible request is unmistakable, verified, and traced live', async ({ page }) => {
  await runDemo(page, 'A')
  // Review before run shows the parsed limits with source spans; nothing has executed yet.
  await expect(page.getByTestId('parsed-constraint')).toHaveCount(2)
  expect(await traceTypes(page)).not.toContain('tool.started')
  await confirmReview(page)
  const banner = page.getByTestId('outcome-banner')
  await expect(banner).toHaveAttribute('data-outcome', 'INFEASIBLE')
  await expect(banner).toContainText('Infeasible. No tested scenario meets all your limits.')
  await expect(page.getByTestId('constraint-matrix').getByText('No', { exact: true })).toHaveCount(3)
  await expect(page.getByTestId('verification')).toContainText('11/11')
  const types = await traceTypes(page)
  for (const t of ['request.interpreted', 'request.validated', 'request.confirmed', 'plan.created', 'tool.completed', 'outcome.decided', 'claims.built', 'verify.passed', 'analysis.completed']) {
    expect(types, t).toContain(t)
  }
  await page.screenshot({ path: join(SHOTS, 'demo_A_infeasible.png'), fullPage: true })
})

test('Demo B: unique feasible result with a prominent timestep-sensitivity warning', async ({ page }) => {
  await runDemo(page, 'B')
  // M4 review: the request names no configuration, so the review, results and run facts say the default was applied.
  await expect(page.getByTestId('config-origin')).toHaveText('Application default. Your request did not specify a configuration.')
  await confirmReview(page)
  const banner = page.getByTestId('outcome-banner')
  await expect(banner).toHaveAttribute('data-outcome', 'FEASIBLE_UNIQUE')
  await expect(page.getByTestId('matrix-config-origin')).toContainText('Application default')
  await expect(page.getByTestId('runfacts-config-origin')).toContainText('Application default')
  await expect(page.getByTestId('sensitivity-alert')).toContainText('S125 is timestep-sensitive')
  await expect(page.getByTestId('cell-S125-0')).toHaveAttribute('data-verdict', 'PASS')
  // Per-configuration verdicts: S125 passes at 1-minute steps (A, C) and fails at 15-minute steps (B, D).
  for (const [k, v] of [['A', 'PASS'], ['B', 'FAIL'], ['C', 'PASS'], ['D', 'FAIL']]) {
    await expect(page.getByTestId(`sens-S125-${k}`).locator('[data-verdict]')).toHaveAttribute('data-verdict', v)
  }
  await expect(page.getByTestId('feasible-B')).toHaveText('none')
  await page.screenshot({ path: join(SHOTS, 'demo_B_sensitive.png'), fullPage: true })
})

test('Demo C: unsupported request is rejected; no scenario is evaluated or explained', async ({ page }) => {
  await runDemo(page, 'C')
  await expect(page.getByTestId('rejected')).toBeVisible()
  const reasons = await page.getByTestId('unsupported-reason').allInnerTexts()
  expect(reasons.join(' ')).toMatch(/UNSIMULATED_SETTING/)
  expect(reasons.join(' ')).toMatch(/REAL_PLANT_SAFETY/)
  const types = await traceTypes(page)
  expect(types).toContain('review.skipped')
  expect(types).not.toContain('explain.started')
  await expect(page.getByTestId('outcome-banner')).toHaveCount(0)
  await page.screenshot({ path: join(SHOTS, 'demo_C_rejected.png'), fullPage: true })
})

test('Near-threshold: 0.99999 d is shown as PASS against 1 d, never as 1.00 d', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('tab', { name: /Build step by step/ }).click()
  await page.getByLabel('Limit 1 metric').selectOption('viol_days_Ntot')
  await page.getByLabel('Limit 1 comparison').selectOption('<')
  await page.getByLabel('Limit 1 value').fill('1')
  await page.getByLabel('Configuration').selectOption('ref_15min')
  await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId('builder-submit').click()
  const cell = page.getByTestId('cell-S100-0')
  await expect(cell).toHaveAttribute('data-verdict', 'PASS')
  await expect(cell).toContainText('0.99999 d')
  await expect(cell).toContainText('Precision raised near the limit')
  await expect(cell).not.toContainText('1.00 d')
  await expect(page.getByTestId('constraint-matrix')).toContainText('1.00000 d')
  await expect(page.getByTestId('outcome-banner')).toHaveAttribute('data-outcome', 'FEASIBLE_UNIQUE')
  await page.screenshot({ path: join(SHOTS, 'near_threshold_builder.png'), fullPage: true })
})

test('Clarification: ambiguous energy wording asks instead of guessing', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('request-text').fill('Which scenario uses the least energy?')
  await expect(page.getByTestId('preview-status')).toHaveText('Will ask a question first')
  await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId('run-button').click()
  await expect(page.getByTestId('clarify')).toBeVisible()
  await expect(page.getByTestId('state')).toHaveText('AWAITING_CLARIFICATION')
  for (const o of ['AE', 'energy_subtotal_AE_PE_ME', 'OCI']) await expect(page.getByTestId(`option-${o}`)).toBeVisible()
  await expect(page.getByTestId('clarify-submit')).toBeDisabled()
  await page.getByTestId('option-energy_subtotal_AE_PE_ME').click()
  await page.getByTestId('clarify-submit').click()
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  expect(await traceTypes(page)).toContain('clarification.answered')
  await page.screenshot({ path: join(SHOTS, 'clarification_answered.png'), fullPage: true })
})

test('Bounded comparison: "Among S100 and S125, which has lower OCI?" names the lower one with values and claims', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('request-text').fill('Among S100 and S125, which has lower OCI?')
  await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId('run-button').click()
  const banner = page.getByTestId('outcome-banner')
  await expect(banner).toHaveAttribute('data-outcome', 'COMPARISON_ONLY')
  const c = page.getByTestId('bounded-comparison')
  await expect(c).toHaveAttribute('data-status', 'WINNER')
  await expect(page.getByTestId('comparison-result')).toContainText('S100 ranks first among the compared scenarios')
  await expect(page.getByTestId('comparison-value-S100')).toContainText('9,196.8')
  await expect(page.getByTestId('comparison-value-S125')).toContainText('10,204.4')
  await expect(page.getByTestId('comparison-difference')).toContainText('+1,007.6')
  await expect(page.getByTestId('comparison-value-S075')).toHaveCount(0)
  await expect(page.getByTestId('comparison-scope')).toContainText('not a global best')
  await expect(page.getByTestId('outcome-headline')).toContainText('Of the scenarios compared (S100 and S125), S100 has the lower')
  await expect(banner).not.toContainText('Best on your objective')
  await expect(page.getByTestId('verification')).toContainText('11/11')
  await page.getByTestId('comparison-difference').getByRole('button').click()
  await expect(page.getByTestId('provenance')).toContainText('JSON paths')
  await page.keyboard.press('Escape')
  await page.screenshot({ path: join(SHOTS, 'bounded_comparison_D07.png'), fullPage: true })
})

test('Unplaced limit number falls back to the structured builder', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('request-text').fill('Ammonia violations must not exceed 10 days.')
  await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId('run-button').click()
  const formQ = page.getByTestId('clarify-form')
  await expect(formQ).toBeVisible()
  await formQ.getByLabel('Limit 1 metric').selectOption('viol_days_SNH')
  await formQ.getByLabel('Limit 1 comparison').selectOption('<=')
  await formQ.getByLabel('Limit 1 value').fill('10')
  await formQ.getByTestId('builder-submit').click()
  await expect(page.getByTestId('outcome-banner')).toHaveAttribute('data-outcome', 'FEASIBLE_UNIQUE')
})

test('Provenance drawer exposes source file, hash, JSON paths and the unrounded value', async ({ page }) => {
  await runDemo(page, 'B', false)
  await expect(page.getByTestId('explanation')).toBeVisible()
  await page.getByTestId('claim-chip').first().click()
  const d = page.getByTestId('provenance')
  await expect(d).toBeVisible()
  await expect(d).toContainText('Source SHA-256')
  await expect(d).toContainText('JSON paths')
  await expect(d.getByTestId('drawer-config-origin')).toContainText('Application default')
  await expect(d).toContainText(/[0-9a-f]{64}/)
  await page.screenshot({ path: join(SHOTS, 'provenance_drawer.png') })
  await page.keyboard.press('Escape')
  await expect(d).toHaveCount(0)
})

test('SSE trace: contiguous persisted sequence, identical after reload (resume)', async ({ page }) => {
  await runDemo(page, 'A', false)
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  await expect(page.getByTestId('trace-status')).toHaveText(/Idle/)
  const seqs = await page.getByTestId('trace-event').evaluateAll((els) => els.map((e) => Number(e.querySelector('span')!.textContent!.slice(1))))
  expect(seqs.length).toBeGreaterThan(20)
  expect(seqs).toEqual(seqs.map((_, i) => i + 1))
  const id = page.url().split('/').pop()!
  const api = await page.request.get(`/api/analyses/${id}/events?after=0`, { headers: { Accept: 'text/event-stream' } })
  const body = await api.text()
  const apiSeqs = [...body.matchAll(/^id: (\d+)$/gm)].map((m) => Number(m[1]))
  expect(apiSeqs).toEqual(seqs)
  const before = await traceTypes(page)
  await page.reload()
  await expect(page.getByTestId('trace-status')).toHaveText(/Idle/)
  expect(await traceTypes(page)).toEqual(before)
})

test('History lists runs; a plain temp directory is honestly reported as ephemeral', async ({ page }) => {
  // The e2e server's data dir is a temp folder, not a mounted volume, so the API and UI must say "ephemeral".
  const h = await (await page.request.get('/healthz')).json()
  expect(h.persistence.mode).toBe('ephemeral')
  expect(h.persistence.reasons).toContain('PG_DATA_DIR is not a mount point')
  await page.goto('/history')
  await expect(page.getByTestId('history-list')).toBeVisible()
  await expect(page.getByTestId('storage-mode')).toContainText('Storage: ephemeral')
  await expect(page.getByTestId('storage-detail')).toContainText('History may be lost on restart')
})

test('Source rules: no em or en dashes in UI text, no client-side number formatting', async () => {
  const files: string[] = []
  const walk = (d: string) => readdirSync(d).forEach((f) => (statSync(join(d, f)).isDirectory() ? walk(join(d, f)) : files.push(join(d, f))))
  walk(join(process.cwd(), 'src'))
  for (const f of files.filter((x) => /\.(tsx?|css)$/.test(x))) {
    const s = readFileSync(f, 'utf8')
    expect(s, f).not.toMatch(/[–—]/)
    expect(s, f).not.toMatch(/toFixed|toPrecision|Intl\.NumberFormat|toLocaleString|Math\.round/)
  }
})

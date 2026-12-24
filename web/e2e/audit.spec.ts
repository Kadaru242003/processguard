import { spawn, type ChildProcess } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test as plain } from '@playwright/test'
import { expect, test, type Page } from './fixtures'

// The findings of the Dec 24 audit that a person meets in the browser. Each works on the question as it was reported.

async function ask(page: Page, text: string, review = true) {
  await page.goto('/')
  await page.getByTestId('request-text').fill(text)
  if (!review) await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId('run-button').click()
}
/** Runs what is shown. A wording outside the strict list of plain ones asks for the scenarios first: all are chosen. */
async function run(page: Page) {
  await expect(page.getByTestId('review')).toBeVisible()
  if (await page.getByTestId('scope-select').count()) {
    for (const s of ['S075', 'S100', 'S125']) await page.getByTestId(`scope-pick-${s}`).click()
    await page.getByTestId('scope-select').click()
  }
  await page.getByTestId('confirm-run').click()
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')
}
const limits = (page: Page) => page.getByTestId('review').getByTestId('parsed-constraint')

test('Mean and 95th percentile: the review shows the limits that are then computed', async ({ page, request }) => {
  await ask(page, 'Lowest OCI with mean ammonia below 4 mg/L and p95 ammonia below 10 mg/L')
  await expect(limits(page)).toHaveText([/Ammonia mean concentration.*< 4 g\/m3/, /Ammonia 95th percentile concentration.*< 10 g\/m3/])
  await page.getByTestId('confirm-run').click()
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')
  const a = await (await request.get(`/api/analyses/${page.url().split('/a/')[1]}`)).json()
  expect(a.request.constraints.map((c: { metric: string; value: number }) => [c.metric, c.value])).toEqual([['fw_mean_SNH', 4], ['p95_SNH', 10]])
  expect(a.outcome.best).toBe('S100')
})

test('One limit for two pollutants is shown and computed for both', async ({ page, request }) => {
  await ask(page, 'What scenario has the lowest OCI with ammonia and TSS violations under 30 days?')
  await expect(limits(page)).toHaveCount(2)
  await expect(page.getByTestId('review')).toContainText('Ammonia violation time')
  await expect(page.getByTestId('review')).toContainText('Suspended solids violation time')
  await page.getByTestId('confirm-run').click()
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')
  expect((await (await request.get(`/api/analyses/${page.url().split('/a/')[1]}`)).json()).outcome.best).toBe('S125')
})

test('Events are shown as events, never as days', async ({ page }) => {
  await ask(page, 'Lowest OCI with ammonia violation events below 100')
  await expect(limits(page)).toHaveText(/Ammonia violation events.*< 100 events/)
  await run(page)
  await expect(page.getByTestId('outcome-banner')).toContainText('S075')
})

test('A frequency can mean two stored counts: one is chosen, then shown with its unit', async ({ page }) => {
  await ask(page, 'Lowest OCI with ammonia violation frequency below 100')
  await expect(page.getByTestId('open-part')).toHaveCount(1)
  await page.getByTestId('summary-viol_events_SNH').click()
  await page.getByRole('button', { name: 'Use these limits' }).click()
  await expect(limits(page)).toHaveText(/Ammonia violation events.*< 100 events/)
})

test('A time condition is named, can only be left out, and the answer is then partial', async ({ page }) => {
  await ask(page, 'Lowest OCI with ammonia violations under 30 days at night')
  const part = page.getByTestId('open-part')
  await expect(part).toContainText('at night')
  await expect(part).toContainText('cannot be split by time')
  await expect(part.getByRole('radio')).toHaveCount(1)
  await page.getByRole('button', { name: 'Use these limits' }).click()
  await expect(page.getByTestId('state')).toHaveText('AWAITING_CLARIFICATION')       // nothing is dropped by not answering
  await page.getByTestId('part-exclude').click()
  await expect(page.getByTestId('partial-warning')).toBeVisible()
  await page.getByRole('button', { name: 'Use these limits' }).click()
  await expect(page.getByTestId('review')).toContainText('Left out, so the answer will be partial')
  await run(page)
  await expect(page.getByTestId('outcome-banner')).toContainText('at night')
  await expect(page.getByTestId('outcome-banner')).not.toContainText('all your limits')
})

test('The event stream: a break is said, the same analysis is followed again, and it runs once', async ({ page, request }) => {
  let calls = 0
  let created = 0
  page.on('request', (r) => { if (r.method() === 'POST' && r.url().endsWith('/api/analyses')) created++ })
  await page.route('**/events?after=*', async (route) => {
    calls++
    if (calls <= 2) return route.abort('connectionreset')
    return route.continue()
  })
  await ask(page, 'Keep ammonia violations at or below 5 days and minimize aeration electricity.', false)
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  await expect(page.getByTestId('connection')).toHaveCount(0)
  expect(calls).toBe(3)
  expect(created).toBe(1)
  const id = page.url().split('/a/')[1]
  const seqs = (await (await request.get(`/api/analyses/${id}/trace`)).json()).events.map((e: { payload: { to?: string } }) => e.payload.to).filter((s: string) => s === 'EXECUTING_TOOLS')
  expect(seqs).toHaveLength(1)
  await page.waitForTimeout(1500)
  expect(calls).toBe(3)       // finished: it is not opened again
})

test('The event stream: after a bounded number of tries the page says so, and goes on when asked', async ({ page }) => {
  await page.clock.install()
  let calls = 0
  let down = true
  await page.route('**/events?after=*', (route) => { calls++; return down ? route.abort('connectionreset') : route.continue() })
  await page.route(/\/api\/analyses\/an_[0-9a-f]{16}$/, async (route) => {
    if (!down) return route.continue()
    const r = await route.fetch()
    return route.fulfill({ response: r, json: { ...(await r.json()), state: 'INTERPRETING' } })     // what the page last heard
  })
  await ask(page, 'Keep ammonia violations at or below 5 days and minimize aeration electricity.', false)
  await expect(page.getByTestId('connection')).toHaveAttribute('data-status', 'reconnecting')
  for (let i = 0; i < 60 && (await page.getByTestId('connection').getAttribute('data-status')) !== 'lost'; i++) await page.clock.runFor(1000)
  await expect(page.getByTestId('connection')).toHaveAttribute('data-status', 'lost')
  const tried = calls
  expect(tried).toBe(7)
  await page.clock.runFor(60_000)
  expect(calls).toBe(tried)
  down = false
  await page.getByTestId('connection-retry').click()
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  await expect(page.getByTestId('connection')).toHaveCount(0)
})

test('The provenance drawer by keyboard alone', async ({ page }) => {
  await ask(page, 'Keep ammonia violations at or below 5 days and minimize aeration electricity.', false)
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')
  const from = page.getByTestId('constraint-matrix').getByRole('button').first()
  await from.focus()
  const name = await from.textContent()
  await page.keyboard.press('Enter')
  const drawer = page.getByRole('dialog', { name: /Provenance of claim/ })
  await expect(drawer).toBeVisible()
  await expect(page.getByRole('button', { name: 'Close provenance' })).toBeFocused()
  const within = () => page.evaluate(() => !!document.activeElement?.closest('[role=dialog]'))
  for (let i = 0; i < 8; i++) { await page.keyboard.press('Tab'); expect(await within()).toBe(true) }
  for (let i = 0; i < 8; i++) { await page.keyboard.press('Shift+Tab'); expect(await within()).toBe(true) }
  await page.keyboard.press('Escape')
  await expect(drawer).toHaveCount(0)
  expect(await page.evaluate(() => document.activeElement?.textContent)).toBe(name)
  await page.keyboard.press('Enter')
  await page.keyboard.press('Enter')        // the close button has the focus
  await expect(drawer).toHaveCount(0)
  expect(await page.evaluate(() => document.activeElement?.textContent)).toBe(name)
})

for (const width of [320, 344, 360, 375, 390, 412, 430]) {
  test(`No page is wider than a phone of ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 780 })
    const fits = async (what: string) =>
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), what).toBeLessThanOrEqual(0)
    for (const p of ['/', '/tour', '/history', '/upload']) {
      await page.goto(p)
      await expect(page.getByTestId('nav-tour')).toBeVisible()
      await page.waitForLoadState('networkidle')
      await fits(p)
      for (const b of await page.locator('header button').all()) {
        const r = (await b.boundingBox())!
        expect(r.x >= 0 && r.x + r.width <= width, `${p} ${await b.getAttribute('aria-label')}`).toBe(true)
      }
    }
    await page.goto('/')
    await page.getByTestId('run-demo-A').click()
    await page.getByTestId('confirm-run').click()
    await expect(page.getByTestId('state')).toHaveText('COMPLETED')
    await fits('answer')
  })
}

test('The home page says which mode it runs in, and the tour says that it asks', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('mode-notice')).toContainText('runs on fixed rules only')
  await expect(page.getByTestId('mode-notice')).toContainText('No AI model is called')
  await expect(page.getByTestId('proof-strip')).toContainText('Not this demo')
  await page.goto('/tour')
  await expect(page.getByTestId('tour-page')).toContainText('stop to ask you something')
  await expect(page.getByTestId('tour-page')).not.toContainText('no review step')
})

// The public demo as it is deployed (its own session cookie, HTTPS origin, frame rules), seen directly and inside another site's page. The two
// https names exist only in this browser: their requests are passed to a server started here.
plain.describe('Public demo', () => {
  const DEMO = 'https://demo.pg-test.example'
  const HOST = 'https://huggingface.co'
  const port = Number(process.env.PG_E2E_PORT ?? 8799) + 100
  let server: ChildProcess
  plain.beforeAll(async () => {
    server = spawn(process.env.PG_PYTHON ?? '/opt/homebrew/bin/python3.11', ['-m', 'processguard.server.api', '--port', String(port)], {
      cwd: '..', stdio: 'ignore',
      env: { ...process.env, PG_DATA_DIR: mkdtempSync(join(tmpdir(), 'pg-e2e-public-')), PG_WEB_DIST: join(process.cwd(), 'dist'), PG_PUBLIC_DEMO: '1', PG_PUBLIC_ORIGIN: DEMO, PG_TRUSTED_PROXY_HOPS: '1', PG_PUBLIC_EXAMPLES: 'on' },
    })
    await expect.poll(async () => fetch(`http://127.0.0.1:${port}/healthz`).then((r) => r.status, () => 0), { timeout: 30_000 }).toBe(200)
  })
  plain.afterAll(() => { server.kill() })
  const serve = async (page: Page) => {
    await page.context().route(`${DEMO}/**`, async (route) => {
      const r = route.request()
      const u = new URL(r.url())
      const response = await route.fetch({ url: `http://127.0.0.1:${port}${u.pathname}${u.search}`, headers: { ...(await r.allHeaders()), 'x-forwarded-proto': 'https', 'x-forwarded-for': '203.0.113.9' } })
      return route.fulfill({ response })
    })
    await page.context().route(`${HOST}/**`, (route) => route.fulfill({ contentType: 'text/html', body: `<!doctype html><title>Space</title><iframe src="${DEMO}/" style="width:1200px;height:800px" sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox"></iframe>` }))
  }

  plain('opened directly, Demo A runs to its answer', async ({ page }) => {
    await serve(page)
    await page.goto(`${DEMO}/`)
    await expect(page.getByTestId('framed')).toHaveCount(0)
    await expect(page.getByTestId('mode-notice')).toContainText('This public demo runs on fixed rules only')
    await page.getByTestId('run-demo-A').click()
    await page.getByTestId('confirm-run').click()
    await expect(page.getByTestId('state')).toHaveText('COMPLETED')
    const cookie = (await page.context().cookies(DEMO)).find((c) => c.name === '__Host-pg_session')!
    expect([cookie.sameSite, cookie.httpOnly, cookie.secure]).toEqual(['Lax', true, true])
  })

  plain('inside another site it says so, starts nothing, and opens the full app where Demo A runs', async ({ page }) => {
    await serve(page)
    let posts = 0
    page.on('request', (r) => { if (r.method() === 'POST' && r.url().endsWith('/api/analyses')) posts++ })
    await page.goto(`${HOST}/spaces/x/processguard`)
    const app = page.frameLocator('iframe')
    await expect(app.getByTestId('framed')).toBeVisible()
    await app.getByTestId('run-demo-A').click()
    await expect(app.getByRole('alert')).toContainText('Open the full app')
    await expect(app.getByText('Analysis not found')).toHaveCount(0)
    expect(posts).toBe(0)
    const [full] = await Promise.all([page.waitForEvent('popup'), app.getByTestId('open-full-app').click()])
    await expect(full.getByTestId('framed')).toHaveCount(0)
    await full.getByTestId('run-demo-A').click()
    await full.getByTestId('confirm-run').click()
    await expect(full.getByTestId('state')).toHaveText('COMPLETED')
  })
})

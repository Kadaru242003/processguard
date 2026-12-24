import { expect, test } from '@playwright/test'
import { createServer } from 'node:http'
import type { AddressInfo } from 'node:net'
import { APPROVAL_KEY } from '../playwright.config'

// A local browser that has not signed in can ask and look, and cannot confirm. These tests start without a sign-in.
async function ask(page: import('@playwright/test').Page, text: string, review = false) {
  await page.goto('/')
  await page.getByTestId('request-text').fill(text)
  if (!review) await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId('run-button').click()
  await expect(page).toHaveURL(/\/a\/an_[0-9a-f]{16}$/)
  return page.url().split('/').pop()!
}

test('A person signs in with the printed code, then confirms and gets the answer', async ({ page, baseURL }) => {
  const id = await ask(page, 'Exclude S075. Lowest OCI.')
  await expect(page.getByTestId('scope-included')).toHaveText('S100, S125')
  await expect(page.getByTestId('sign-in')).toBeVisible()
  await expect(page.getByTestId('confirm-run')).toHaveCount(0)
  const shown = await (await page.request.get(`/api/analyses/${id}`)).json()
  expect([shown.sign_in_required, shown.confirm_token, shown.scenario_scope.token]).toEqual([true, null, null])
  for (const body of [{ actor: 'human', confirmed: true, scenario_ids: ['S100', 'S125'], token: 'f'.repeat(64) }, {}]) {
    expect((await page.request.post(`/api/analyses/${id}/confirm`, { data: body, headers: { Origin: baseURL! } })).status()).toBe(401)
  }
  await page.getByLabel('Sign in to confirm').fill('not-the-printed-code')
  await page.getByTestId('sign-in-submit').click()
  await expect(page.getByRole('alert')).toContainText('not the code')
  await expect(page.getByTestId('confirm-run')).toHaveCount(0)
  await page.getByLabel('Sign in to confirm').fill(APPROVAL_KEY)
  await page.getByTestId('sign-in-submit').click()
  await expect(page.getByTestId('sign-in')).toHaveCount(0)
  expect((await (await page.request.get(`/api/analyses/${id}`)).json()).outcome).toBeNull()     // signing in confirms nothing
  await page.getByTestId('confirm-run').click()
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')
  await expect(page.getByTestId('outcome-headline')).toContainText('S100')
})

test('The printed link signs in and leaves no code in the address; the review step needs it too', async ({ page }) => {
  await ask(page, 'Which scenario has the lowest OCI?', true)
  await expect(page.getByTestId('review')).toBeVisible()
  await expect(page.getByTestId('sign-in')).toBeVisible()
  await expect(page.getByTestId('confirm-run')).toHaveCount(0)
  const url = page.url()
  await page.goto('/history')
  await page.goto(`${url}#approve=${APPROVAL_KEY}`)
  await expect(page.getByTestId('confirm-run')).toBeVisible()
  expect(page.url()).toBe(url)
  await page.getByTestId('confirm-run').click()
  await expect(page.getByTestId('outcome-headline')).toBeVisible()
})

test('Another local web server opened in the same tab learns nothing it could confirm with', async ({ page, context }) => {
  const seen: string[] = []
  const other = createServer((req, res) => {
    seen.push(JSON.stringify(req.headers))
    res.setHeader('Content-Type', 'text/html')
    res.end('<!doctype html><title>preview</title>')
  })
  await new Promise<void>((done) => { other.listen(0, '127.0.0.1', done) })
  try {
    await page.goto(`/#approve=${APPROVAL_KEY}`)
    await expect.poll(() => page.evaluate(() => sessionStorage.getItem('pg-approver'))).toMatch(/^[\w-]{43}$/)
    const session = await page.evaluate(() => sessionStorage.getItem('pg-approver')!)
    expect(await context.cookies()).toEqual([])
    await page.goto(`http://127.0.0.1:${(other.address() as AddressInfo).port}/`)
    expect(await page.evaluate(() => [sessionStorage.length, localStorage.length, document.cookie])).toEqual([0, 0, ''])
    expect(seen.length).toBeGreaterThan(0)
    expect(seen.join()).not.toContain(session)
    expect(seen.join()).not.toContain(APPROVAL_KEY)
  } finally {
    other.close()
  }
})

test('Another page cannot hold ProcessGuard in a hidden frame and take a click for the confirmation', async ({ page, baseURL }) => {
  let id = ''
  const other = createServer((_, res) => {
    res.setHeader('Content-Type', 'text/html')
    res.end(`<!doctype html><title>preview</title><iframe src="${baseURL}/a/${id}" style="width:1200px;height:900px"></iframe>`)
  })
  await new Promise<void>((done) => { other.listen(0, '127.0.0.1', done) })
  try {
    await page.goto(`/#approve=${APPROVAL_KEY}`)
    await expect.poll(() => page.evaluate(() => sessionStorage.getItem('pg-approver'))).not.toBeNull()
    id = await ask(page, 'Exclude S075. Lowest OCI.')
    await expect(page.getByTestId('confirm-run')).toBeVisible()
    for (const host of ['127.0.0.1', 'localhost']) {
      const refused = page.waitForEvent('console', { predicate: (m) => m.text().includes('frame-ancestors') })
      await page.goto(`http://${host}:${(other.address() as AddressInfo).port}/`)
      await refused
      await expect(page.frameLocator('iframe').getByTestId('confirm-run')).toHaveCount(0)
    }
    expect((await (await page.request.get(`/api/analyses/${id}`)).json()).outcome).toBeNull()
  } finally {
    other.close()
  }
})

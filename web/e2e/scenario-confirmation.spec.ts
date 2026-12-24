import { expect, test, type Page } from './fixtures'

// Nothing is computed before the user has confirmed the exact scenarios. Each question runs without the review step, so
// only the scenario confirmation can hold it.
async function ask(page: Page, text: string) {
  await page.goto('/')
  await page.getByTestId('request-text').fill(text)
  await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId('run-button').click()
  await expect(page).toHaveURL(/\/a\/an_[0-9a-f]{16}$/)
  return page.url().split('/').pop()!
}

async function expectNothingComputed(page: Page, id: string) {
  const a = await (await page.request.get(`/api/analyses/${id}`)).json()
  expect(a.outcome).toBeNull()
  expect((await (await page.request.get(`/api/analyses/${id}/claims`)).json()).claims).toEqual([])
  await expect(page.getByTestId('outcome-banner')).toHaveCount(0)
}

async function expectAnswer(page: Page, id: string, ids: string[]) {
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')
  const r = await (await page.request.get(`/api/analyses/${id}/report?format=json`)).json()
  expect([...r.request.scenario_ids].sort()).toEqual(ids)
  expect(new Set(r.claims.map((c: { scenario_id: string | null }) => c.scenario_id).filter(Boolean))).toEqual(new Set(ids))
  for (const s of [r.outcome.best, ...r.outcome.feasible_set].filter(Boolean)) expect(ids).toContain(s)
}

const CLEAR: [string, string[], string[]][] = [
  ['Then narrow it to S100 and S125.', ['S100', 'S125'], ['S075']],
  ['Use S075 and S100. Replace S075 with S125.', ['S100', 'S125'], ['S075']],
  ['Exclude S125; compare S075 and S100.', ['S075', 'S100'], ['S125']],
  ['Compare S075 and S100 by OCI.', ['S075', 'S100'], ['S125']],
  ['Exclude S125. Lowest OCI.', ['S075', 'S100'], ['S125']],
]
for (const [text, included, excluded] of CLEAR) {
  test(`Clear: ${text}`, async ({ page }) => {
    const id = await ask(page, text)
    await expect(page.getByTestId('scope-included')).toHaveText(included.join(', '))
    await expect(page.getByTestId('scope-excluded')).toHaveText(excluded.join(', '))
    await expect(page.getByTestId('scope-text')).toContainText('The question reads as: use')
    await expectNothingComputed(page, id)
    await page.getByTestId('confirm-run').click()
    await expectAnswer(page, id, included)
  })
}

const UNSURE: [string, string][] = [
  ["Use S075, S100 and S125. We can't use S075.", 'S075, S100, S125'],
  ['Use S100 and stay away from S075.', 'S075, S100'],
  ['Which run has the lowest OCI if S075 is off limits?', 'S075'],
]
test('The limits and the goal are confirmed too', async ({ page }) => {
  const id = await ask(page, 'Ammonia violations under 60 days. Exclude every such run. Lowest OCI.')
  await expect(page.getByTestId('scope-reading')).toContainText('days of ammonia violations below 60 are kept')
  await expect(page.getByTestId('scope-reading')).toContainText('Configuration: 1-minute step')
  await expect(page.getByTestId('scope-reading')).toContainText('lowest Operating Cost Index is named best')
  await expectNothingComputed(page, id)
})

for (const [text, names] of UNSURE) {
  test(`Unclear: ${text}`, async ({ page }) => {
    const id = await ask(page, text)
    await expect(page.getByTestId('scope-unresolved')).toHaveText(names)
    await expect(page.getByTestId('scope-included')).toHaveText('Not decided yet')
    await expect(page.getByTestId('confirm-run')).toHaveCount(0)
    await expect(page.getByTestId('scope-select')).toBeDisabled()
    await expect(page.locator('[data-testid^="scope-pick-"][aria-pressed="true"]')).toHaveCount(0)
    await page.getByTestId('scope-pick-S100').click()
    await page.getByTestId('scope-pick-S125').click()
    await page.getByTestId('scope-select').click()
    await expect(page.getByTestId('scope-included')).toHaveText('S100, S125')
    await expect(page.getByTestId('scope-excluded')).toHaveText('S075')
    await expectNothingComputed(page, id)
    await page.getByTestId('confirm-run').click()
    await expectAnswer(page, id, ['S100', 'S125'])
  })
}

for (const text of ['Exclude runs with ammonia violations above 30 days. Lowest OCI. S125 and S075 too.',
  'Exclude runs with ammonia violations above 30 days; also S125 and S075; lowest OCI.']) {
  test(`Asked first, then confirmed: ${text}`, async ({ page }) => {
    const id = await ask(page, text)
    const form = page.getByTestId('clarify-form')
    await expect(form).toContainText('S075, S125')
    // no scenario is chosen for the user, and the form cannot be sent without one
    await expect(form.locator('fieldset button[aria-pressed="true"]')).toHaveCount(0)
    await page.getByTestId('builder-submit').click()
    await expect(form).toContainText('Select at least one scenario.')
    await form.getByRole('button', { name: /S100/ }).click()
    await form.getByRole('button', { name: /S075/ }).click()
    await page.getByTestId('builder-submit').click()
    await expect(page.getByTestId('scope-included')).toHaveText('S075, S100')
    await expectNothingComputed(page, id)
    await page.getByTestId('confirm-run').click()
    await expectAnswer(page, id, ['S075', 'S100'])
  })
}

test('Changing the selection takes the confirmation away until the new set is shown', async ({ page, me }) => {
  const id = await ask(page, 'Exclude S125. Lowest OCI.')
  await expect(page.getByTestId('confirm-run')).toBeVisible()
  const old = (await (await page.request.get(`/api/analyses/${id}`, { headers: me })).json()).scenario_scope
  await page.getByTestId('scope-pick-S075').click()
  await expect(page.getByTestId('confirm-run')).toHaveCount(0)
  await page.getByTestId('scope-pick-S125').click()
  await page.getByTestId('scope-select').click()
  await expect(page.getByTestId('scope-included')).toHaveText('S100, S125')
  const stale = await page.request.post(`/api/analyses/${id}/confirm`, { data: { scenario_ids: old.included, token: old.token }, headers: me })
  expect(stale.status()).toBe(409)
  await expectNothingComputed(page, id)
  await page.reload()
  await expect(page.getByTestId('scope-included')).toHaveText('S100, S125')
  await page.getByTestId('confirm-run').click()
  await expectAnswer(page, id, ['S100', 'S125'])
})

test('The same step with the review on, and none when no scenario is named', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('request-text').fill('Compare S075 and S100 by OCI.')
  await page.getByTestId('run-button').click()
  await expect(page.getByTestId('review')).toContainText('Confirm the scenarios and the reading before anything runs')
  await expect(page.getByTestId('confirm-run')).toHaveCount(1)
  const id = await ask(page, 'Which scenario has the lowest OCI?')
  await expectAnswer(page, id, ['S075', 'S100', 'S125'])
  await expect(page.getByTestId('scenario-scope')).toHaveCount(0)
})

test('Neither the limits form nor the builder presents a guess as the choice of the user', async ({ page }) => {
  await ask(page, "Use S075, S100 and S125. We can't use S075. Ammonia under 2 mg/L. Lowest OCI.")
  await expect(page.getByTestId('scenarios-later')).toBeVisible()
  await expect(page.getByTestId('clarify-form').getByRole('button', { name: /S075/ })).toHaveCount(0)
  await page.getByTestId('part-exclude').first().click()
  await page.getByTestId('builder-submit').click()
  await expect(page.getByTestId('scenario-scope')).toHaveAttribute('data-status', 'unresolved')
  await page.getByTestId('edit-request').click()
  await expect(page.getByTestId('builder')).toBeVisible()
  await expect(page.getByTestId('builder').locator('fieldset button[aria-pressed="true"]')).toHaveCount(0)
  await page.getByTestId('builder').getByRole('button', { name: /S125/ }).click()
  await page.getByTestId('builder').getByRole('button', { name: /S100/ }).click()
  await page.getByTestId('builder-submit').click()
  await expect(page).toHaveURL(/\/a\/an_[0-9a-f]{16}$/)
  await expect(page.getByTestId('scope-included')).toHaveText('S100, S125')
  await page.getByTestId('confirm-run').click()
  await expectAnswer(page, page.url().split('/').pop()!, ['S100', 'S125'])
})

test('Judge tour, check 3: the scenarios are chosen first, and the winner is the same', async ({ page }) => {
  await page.goto('/tour')
  await page.getByRole('button', { name: /run|start/i }).first().click()
  await expect(page.getByTestId('outcome-headline')).toContainText('S125')
  await page.getByTestId('tour-next').click()
  await expect(page.getByTestId('clarify')).toBeVisible()
  await page.getByTestId('tour-next').click()
  await expect(page.getByTestId('tour-banner')).toContainText('pick all three and confirm')
  for (const s of ['S075', 'S100', 'S125']) await page.getByTestId(`scope-pick-${s}`).click()
  await page.getByTestId('scope-select').click()
  await expect(page.getByTestId('scope-included')).toHaveText('S075, S100, S125')
  await page.getByTestId('confirm-run').click()
  await expect(page.getByTestId('outcome-headline')).toContainText('S125')
})

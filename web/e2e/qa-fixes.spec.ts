import { expect, test, type Page } from './fixtures'

async function ask(page: Page, text: string) {
  await page.goto('/')
  await page.getByTestId('request-text').fill(text)
  await page.getByTestId('review-toggle').uncheck()
  await page.getByTestId('run-button').click()
  await expect(page).toHaveURL(/\/a\/an_[0-9a-f]{16}$/)
}
const stage = (page: Page, id: string) => page.locator(`[data-testid="stage-rail"] [data-stage="${id}"]`)

test('Stage rail: a declined question shows Compute skipped and Decide done; page and tour use the same words', async ({ page }) => {
  await page.goto('/tour')
  await expect(page.locator('body')).toContainText('Outside what was simulated')
  await ask(page, 'Which scenario keeps phosphorus under 1 mg/L?')
  const rejected = page.getByTestId('rejected')
  await expect(rejected).toContainText('Outside what was simulated')
  await expect(rejected).toContainText('Outside scope')
  await expect(rejected).toContainText('phosphorus')
  await expect(stage(page, 'tools')).toHaveAttribute('data-status', 'skipped')
  await expect(stage(page, 'tools')).toContainText('No calculation was run')
  await expect(stage(page, 'outcome')).toHaveAttribute('data-status', 'done')
  await expect(stage(page, 'outcome')).toContainText('Request declined')
})

test('Stage rail: a completed answer is unchanged', async ({ page }) => {
  await ask(page, 'Which scenario uses the least blower power while keeping ammonia violations under 30 days?')
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  for (const id of ['interpret', 'validate', 'tools', 'outcome', 'explain', 'verify']) await expect(stage(page, id)).toHaveAttribute('data-status', 'done')
  await expect(page.getByTestId('stage-rail')).not.toContainText('No calculation was run')
  await expect(page.getByTestId('stage-rail')).not.toContainText('Request declined')
})

test('Permit limit and vague energy: two questions, readable words, stages waiting', async ({ page }) => {
  await ask(page, 'Which scenario keeps effluent ammonia under the 2 mg/L permit limit at the lowest energy?')
  const card = page.getByTestId('clarify')
  await expect(card).toContainText('Your request needs a decision before anything runs')
  await expect(card).toContainText('a condition the stored results cannot check')
  await expect(page.getByTestId('clarify-question')).toHaveCount(1)
  await expect(page.getByTestId('clarify-question')).toContainText('lowest energy')
  await expect(page.getByTestId('open-part')).toHaveCount(1)
  await expect(page.getByTestId('open-part').locator('legend')).toHaveText('ammonia under the 2 mg/L permit limit')
  await expect(page.getByTestId('clarify-form')).toContainText('does not establish permit compliance')
  await expect(page.locator('[data-testid^="option-"][data-testid$="_SNH"]')).toHaveCount(0)
  await expect(card).not.toContainText(/viol_|fw_mean|p95_|energy_subtotal/)
  await expect(stage(page, 'validate')).toHaveAttribute('data-status', 'waiting')
  await expect(stage(page, 'tools')).toHaveAttribute('data-status', 'pending')
  await expect(stage(page, 'outcome')).toHaveAttribute('data-status', 'pending')
})

test('Clarification options: readable names and catalog units on the page, internal ids in the payload', async ({ page }) => {
  await ask(page, 'Which scenario has the least ammonia?')
  const want: [string, string, string][] = [
    ['viol_days_SNH', 'Ammonia violation time', '(days)'],
    ['viol_events_SNH', 'Ammonia violation events', '(events)'],
    ['viol_pct_SNH', 'Ammonia violation time share', '(%)'],
    ['fw_mean_SNH', 'Ammonia mean concentration', '(g/m3)'],
    ['p95_SNH', 'Ammonia 95th percentile concentration', '(g/m3)'],
  ]
  for (const [id, title, unit] of want) {
    await expect(page.getByTestId(`option-${id}`)).toContainText(title)
    await expect(page.getByTestId(`option-${id}`)).toContainText(unit)
  }
  await expect(page.getByTestId('clarify')).not.toContainText(/viol_|fw_mean|p95_/)
  await page.getByTestId('option-fw_mean_SNH').click()
  const sent = page.waitForRequest((r) => r.url().endsWith('/clarify'))
  await page.getByTestId('clarify-submit').click()
  expect((await sent).postDataJSON()).toEqual({ answers: { 0: 'fw_mean_SNH' } })
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
})

const VARIANT = 'Which scenario keeps effluent ammonia under 2 mg/L permit limit at the lowest aeration energy?'

test('Concentration limit: nothing runs until a summary is chosen, and it is shown in g/m3, never in days', async ({ page }) => {
  await ask(page, VARIANT)
  const part = page.getByTestId('open-part')
  await expect(part.getByTestId('summary-fw_mean_SNH')).toContainText('Ammonia mean concentration')
  await expect(part.getByTestId('summary-fw_mean_SNH')).toContainText('(g/m3)')
  await expect(part.getByTestId('summary-p95_SNH')).toContainText('Ammonia 95th percentile concentration')
  await expect(part.getByRole('radio', { checked: true })).toHaveCount(0)
  await expect(part).toContainText('below 2 mg/L')
  await expect(part.getByRole('combobox')).toHaveCount(0)
  // sending the builder without a choice computes nothing
  await page.getByTestId('builder-submit').click()
  await expect(page.getByTestId('trace').getByText('Answer received')).toBeVisible()
  await expect(page.getByTestId('state')).toHaveText('AWAITING_CLARIFICATION')
  await expect(page.getByTestId('outcome-banner')).toHaveCount(0)
  await part.getByTestId('summary-p95_SNH').click()
  const sent = page.waitForRequest((r) => r.url().endsWith('/clarify'))
  await page.getByTestId('builder-submit').click()
  expect((await sent).postDataJSON().answers.form.clauses).toEqual({ q1: { action: 'limit', constraint: { metric: 'p95_SNH', operator: '<', value: 2 } } })
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  await expect(page.getByTestId('constraint-matrix')).toContainText('Ammonia 95th percentile concentration')
  await expect(page.getByTestId('constraint-matrix')).toContainText('g/m3')
  await expect(page.getByTestId('constraint-matrix')).not.toContainText(/2(\.00)? d\b/)
})

test('Concentration limit: left out on purpose gives a partial answer that names it', async ({ page }) => {
  await ask(page, VARIANT)
  await page.getByTestId('open-part').getByTestId('part-exclude').click()
  await expect(page.getByTestId('partial-warning')).toBeVisible()
  await page.getByTestId('builder-submit').click()
  await expect(page.getByTestId('outcome-banner')).toContainText('ammonia under 2 mg/L permit limit')
})

test('Concentration limit: with energy also open, each is answered on its own, and the review shows g/m3', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('request-text').fill('Which scenario keeps ammonia below 2 mg/L and minimizes energy?')
  await page.getByTestId('run-button').click()
  await page.getByTestId('summary-fw_mean_SNH').click()
  await page.getByTestId('builder-submit').click()
  await expect(page.getByTestId('clarify-form')).toHaveCount(0)
  await page.getByTestId('option-AE').click()
  await page.getByTestId('clarify-submit').click()
  const review = page.getByTestId('review')
  await expect(review.getByTestId('parsed-constraint')).toContainText('Ammonia mean concentration')
  await expect(review.getByTestId('parsed-constraint')).toContainText('< 2 g/m3')
  await expect(review.getByTestId('parsed-clauses')).toContainText('Ammonia mean concentration < 2 g/m3')
  await page.getByTestId('confirm-run').click()
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
})

test('Concentration limits on total nitrogen and TSS: each is asked about, in g/m3, and both are needed', async ({ page }) => {
  await ask(page, 'Keep total nitrogen under 15 mg/L and TSS at or below 15.89 mg/L at the lowest operating cost index.')
  const parts = page.getByTestId('open-part')
  await expect(parts).toHaveCount(2)
  await expect(parts.nth(0).getByTestId('summary-fw_mean_Ntot')).toContainText('Total nitrogen mean concentration')
  await expect(parts.nth(0).getByTestId('summary-p95_Ntot')).toContainText('(g/m3)')
  await expect(parts.nth(1).getByTestId('summary-fw_mean_TSS')).toContainText('Suspended solids mean concentration')
  await expect(parts.nth(1).getByTestId('summary-p95_TSS')).toContainText('(g/m3)')
  await expect(parts.nth(1)).toContainText('at or below 15.89 mg/L')
  await expect(page.getByRole('radio', { checked: true })).toHaveCount(0)
  await parts.nth(0).getByTestId('summary-fw_mean_Ntot').click()
  await page.getByTestId('builder-submit').click()
  await expect(parts).toHaveCount(1)
  await expect(page.getByTestId('outcome-banner')).toHaveCount(0)
  await parts.getByTestId('summary-fw_mean_TSS').click()
  await page.getByTestId('builder-submit').click()
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  const matrix = page.getByTestId('constraint-matrix')
  await expect(matrix).toContainText('Total nitrogen mean concentration')
  await expect(matrix).toContainText('Suspended solids mean concentration')
  await expect(matrix).not.toContainText(/violation/i)
})

test('An exclusion is offered the way it was stated: the runs above the number are the ones left out', async ({ page }) => {
  await ask(page, 'Drop any run where TSS exceeds 15.89 mg/L, then minimise aeration energy.')
  const part = page.getByTestId('open-part')
  await expect(part).toHaveCount(1)
  await expect(part.locator('legend')).toHaveText('Drop any run where TSS exceeds 15.89 mg/L')
  await expect(part).toContainText('A run passes when it is at most 15.89 mg/L')
  await expect(page.getByTestId('clarify-form')).toContainText('The runs to drop are left out')
  await page.getByTestId('summary-fw_mean_TSS').click()
  await page.getByRole('button', { name: 'Use these limits' }).click()
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  await expect(page.getByTestId('outcome-banner')).toContainText('S075 ranks best')
  await expect(page.getByTestId('outcome-banner')).not.toContainText('Partial answer')
})

test('Two pollutants and one number: the one the data lacks can only be left out, and the answer says so', async ({ page }) => {
  await ask(page, 'Ammonia and nitrite under 2 mg/L')
  await expect(page.getByTestId('open-part')).toHaveCount(2)
  const nitrite = page.getByTestId('open-part').filter({ hasText: 'nitrite under 2 mg/L' })
  await expect(nitrite).toContainText('cannot be checked as written')
  await expect(nitrite.getByRole('radio')).toHaveCount(1)
  await page.getByTestId('summary-fw_mean_SNH').click()
  await nitrite.getByTestId('part-exclude').click()
  await expect(page.getByTestId('partial-warning')).toBeVisible()
  await page.getByRole('button', { name: 'Use these limits' }).click()
  await expect(page.getByTestId('outcome-banner')).toBeVisible()
  await expect(page.locator('body')).toContainText('Partial answer')
  await expect(page.locator('body')).toContainText('nitrite under 2 mg/L')
})

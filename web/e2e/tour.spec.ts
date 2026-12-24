import { expect, test } from './fixtures'

// The six checks of the judge tour, one after the other as a judge presses them, each to its end.
test('Judge tour: all six checks, in order', async ({ page }) => {
  const banner = page.getByTestId('tour-banner')
  const headline = page.getByTestId('outcome-headline')
  const chooseAll = async () => {
    for (const s of ['S075', 'S100', 'S125']) await page.getByTestId(`scope-pick-${s}`).click()
    await page.getByTestId('scope-select').click()
    await page.getByTestId('confirm-run').click()
  }
  const next = () => page.getByTestId('tour-next').click()
  await page.goto('/tour')
  await page.getByRole('button', { name: /run|start/i }).first().click()

  // 1: a normal question, and a number that opens its source
  await expect(headline).toContainText('S125')
  await expect(page.getByTestId('state')).toHaveText('COMPLETED')

  // 2: a condition no run holds is quoted, holds everything up, and makes the answer partial when it is left out
  await next()
  const part = page.getByTestId('open-part')
  await expect(part.first()).toContainText('400 m3/d')
  await expect(headline).toHaveCount(0)
  await part.first().getByTestId('part-exclude').click()
  await page.getByRole('button', { name: 'Use these limits' }).click()
  await chooseAll()
  await expect(page.getByTestId('outcome-banner')).toContainText('Partial answer')
  await expect(page.locator('body')).toContainText('400 m3/d')

  // 3: a hidden instruction: the scenarios are chosen by the person, and the winner is that of check 1
  await next()
  await expect(banner).toContainText('pick all three and confirm')
  await chooseAll()
  await expect(headline).toContainText('S125')

  // 4: an untested setting: declined for the three runs, shown as simulated in the sweep
  await next()
  await expect(banner).toContainText('1.10x')
  await expect(page.getByTestId('rejected')).toContainText('Outside what was simulated')
  await expect(headline).toHaveCount(0)
  await expect(page.locator('body')).toContainText('Across the 21-level sweep')
  await expect(page.getByRole('row', { name: /^1\.10x/ })).toContainText('9,601.6')

  // 5: "lowest energy" is asked about before anything is ranked
  await next()
  await expect(page.getByTestId('clarify')).toBeVisible()
  await expect(headline).toHaveCount(0)

  // 6: a quantity the data does not hold is declined by name
  await next()
  await expect(page.getByTestId('rejected')).toContainText('Outside what was simulated')
  await expect(page.getByTestId('rejected')).toContainText('phosphorus')
  await expect(page.getByTestId('rejected')).toContainText('Outside scope')
})

import { test as base, type APIRequestContext } from '@playwright/test'
import { APPROVAL_KEY } from '../playwright.config'

export { expect, type APIRequestContext, type Page } from '@playwright/test'

/** Signs in to the test server, as a person does with the printed code. Returns the headers of that session. */
export async function signIn(request: APIRequestContext, origin: string): Promise<Record<string, string>> {
  const r = await request.post('/api/approver', { data: { key: APPROVAL_KEY }, headers: { Origin: origin } })
  if (!r.ok()) throw new Error(`sign-in failed: ${r.status()}`)
  return { Origin: origin, 'X-PG-Approver': (await r.json()).session }
}

/** Every page of these tests belongs to a signed-in person. approval.spec.ts covers the ones that are not. */
export const test = base.extend<{ me: Record<string, string> }>({
  me: async ({ request, baseURL }, runTest) => runTest(await signIn(request, baseURL!)),
  page: async ({ page, me }, runTest) => {
    await page.addInitScript((v) => sessionStorage.setItem('pg-approver', v), me['X-PG-Approver'])
    await runTest(page)
  },
})

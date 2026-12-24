import { defineConfig } from '@playwright/test'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

// Each run starts the real Python API (mock model, stdlib only) on a fresh, throwaway data directory,
// serving the production build in web/dist. Nothing is deployed; the server binds 127.0.0.1 only.
const dataDir = mkdtempSync(join(tmpdir(), 'pg-e2e-'))
// Shards can run side by side, each with its own server, data and port: tools/browser_tests.sh
const PORT = Number(process.env.PG_E2E_PORT ?? 8799)
// The sign-in code of the throwaway server started below. The tests' browser signs in with it (e2e/fixtures.ts).
export const APPROVAL_KEY = 'browser-tests-only'

export default defineConfig({
  testDir: './e2e',
  outputDir: `test-results/${PORT}`,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list'], ['json', { outputFile: process.env.PG_E2E_JSON ?? '../evals/results/playwright.json' }]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    trace: 'retain-on-failure',
  },
  webServer: {
    command: `${process.env.PG_PYTHON ?? '/opt/homebrew/bin/python3.11'} -m processguard.server.api --port ${PORT}`,
    cwd: '..',
    env: { PG_DATA_DIR: dataDir, PG_WEB_DIST: join(process.cwd(), 'dist'), PG_APPROVAL_KEY: APPROVAL_KEY,
      // one browser asks more in a minute than a person would
      PG_RATE_LIMIT_WORK: process.env.PG_RATE_LIMIT_WORK ?? '300/60' },
    url: `http://127.0.0.1:${PORT}/healthz`,
    reuseExistingServer: false,
    timeout: 30_000,
  },
})

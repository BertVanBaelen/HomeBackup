import { defineConfig } from '@playwright/test'

// The accessibility matrix (npm run a11y): the built UI served by the backend in demo mode.
// PYTHON is the interpreter that has the backend installed (default `python`);
// A11Y_CHANNEL picks an installed browser (default Google Chrome; `msedge` works too). Nothing is downloaded.
const port = 8099
export default defineConfig({
  testDir: '.',
  testMatch: '*.a11y.ts',
  outputDir: '../test-results',
  reporter: 'list',
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}/`,
    channel: process.env.A11Y_CHANNEL || 'chrome',
    reducedMotion: 'reduce',
  },
  webServer: {
    command: `"${process.env.PYTHON || 'python'}" -m uvicorn homebackup.main:app_factory --factory --app-dir ../backend --host 127.0.0.1 --port ${port}`,
    cwd: '..',
    url: `http://127.0.0.1:${port}/api/v1/status`,
    env: { HOMEBACKUP_DEMO: '1', HOMEBACKUP_STATIC: 'dist' },
    reuseExistingServer: !process.env.CI,
  },
})

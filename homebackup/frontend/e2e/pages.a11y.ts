import AxeBuilder from '@axe-core/playwright'
import { type Page, expect, test } from '@playwright/test'

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const WIDTHS = [1024, 820, 390]
const THEMES = ['light', 'dark'] as const
/** The third entry mocks the API before the page loads. */
const PAGES: [string, string | (() => Promise<string>), ((page: Page) => Promise<void>)?][] = [
  ['Dashboard', '#/'],
  ['Item editor', '#/items/it5'],
  ['Plan preview', '#/items/it5/plan'],
  ['Run details', async () => `#/runs/${(await (await fetch('http://127.0.0.1:8099/api/v1/runs?limit=1')).json()).runs[0].id}`],
  ['Failed run', async () => `#/runs/${(await (await fetch('http://127.0.0.1:8099/api/v1/runs?status=failure&limit=1')).json()).runs[0].id}`],
  ['History', '#/history'],
  ['Targets', '#/targets'],
  ['Target sheet', '#/targets/tg1'],
  ['Cloud target sheet', '#/targets/tg9', cloudTarget],
  ['Settings', '#/settings'],
  ['Dashboard, fresh install', '#/', freshInstall],
  ['History, nothing ran', '#/history', freshInstall],
  ['Targets, none yet', '#/targets', freshInstall],
]

/** The API answers with one Storage Box target: the demo data has no cloud target. */
async function cloudTarget(page: Page) {
  await page.route(/api\/v1\/targets$/, (r) => r.fulfill({ json: [{
    id: 'tg9', name: 'box', kind: 'cloud', provider: 'hetzner_storagebox', host: 'u123456.your-storagebox.de', username: 'u123456',
    host_key: 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5', folder: 'homebackup', budget_hours: 6, filesystem: null, find_by: null, ident: null,
    protocol: null, share: null, account_id: null, jurisdiction: null, bucket: null, mount_options: '', rsync_flags: '',
    min_free_bytes: 0, password_set: true, used_by: [], status: { ok: true, problem: null, device: null, free_bytes: null },
  }] }))
}

/** The API answers as a fresh install would (no items, targets or runs), to check the guide and empty states. */
async function freshInstall(page: Page) {
  await page.route(/api\/v1\/(items|targets)$/, (r) => r.fulfill({ json: [] }))
  await page.route(/api\/v1\/runs\?/, (r) => r.fulfill({ json: { runs: [], total: 0, counts: { success: 0, warning: 0, failure: 0, running: 0 } } }))
  await page.route(/api\/v1\/status$/, async (r) =>
    r.fulfill({ json: { ...(await (await r.fetch()).json()), running: [], attention: [], queue: [] } }))
}

for (const [name, route, mock] of PAGES) {
  for (const width of WIDTHS) {
    for (const theme of THEMES) {
      test(`${name} · ${width}px · ${theme}`, async ({ page }) => {
        await page.setViewportSize({ width, height: 900 })
        await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
        await mock?.(page)
        await page.goto(typeof route === 'string' ? route : await route())
        await expect(page.locator('html')).toHaveClass(theme === 'dark' ? /dark/ : /^(?!.*dark)/)
        await expect(page.locator('h1, [role="dialog"]').first()).toBeVisible()
        await page.waitForLoadState('networkidle')
        // the guide or the empty state is on screen, not the demo data
        if (mock === freshInstall) await expect(page.locator('h2').first()).toHaveText(/first backup|Nothing has run|No targets/)
        const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze()
        const report = violations.map((v) =>
          `${v.id} (${v.impact}): ${v.help}\n${v.nodes.map((n) => `    ${n.target.join(' ')}: ${n.failureSummary?.split('\n').slice(1).join(' ')}`).join('\n')}`).join('\n')
        if (report) console.log(`\n[${name} · ${width}px · ${theme}] ${violations.length} violation(s)\n${report}`)
        expect(violations.map((v) => v.id), report).toEqual([])
      })
    }
  }
}

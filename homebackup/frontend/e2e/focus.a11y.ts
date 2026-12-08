import { expect, test } from '@playwright/test'

// WCAG 2.4.11 (and the spec: "fully visible"): a focused control is never covered by the editor's sticky Save bar.
for (const width of [1024, 820, 390]) {
  test(`focus is never hidden behind the sticky bar · ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    await page.goto('#/items/it5')
    await expect(page.locator('h1')).toBeVisible()
    const hidden: string[] = []
    for (let i = 0; i < 60; i++) {
      await page.keyboard.press('Tab')
      const r = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement
        const bar = document.querySelector('[data-sticky-bar]') as HTMLElement
        if (!el || el === document.body || !bar || bar.contains(el)) return null
        const a = el.getBoundingClientRect()
        const b = bar.getBoundingClientRect()
        return a.bottom > b.top + 1 ? `${el.tagName} "${el.getAttribute('aria-label') ?? el.textContent?.trim().slice(0, 30)}"` : null
      })
      if (r) hidden.push(r)
    }
    expect(hidden).toEqual([])
  })
}

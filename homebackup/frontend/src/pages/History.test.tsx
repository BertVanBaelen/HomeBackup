import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '@/i18n'
import { mockApi, renderPage } from '@/test/render'
import { History } from './History'

beforeAll(() => i18n.changeLanguage('en'))

test('lists runs with retention note and filters by result', async () => {
  mockApi()
  renderPage(<History />)
  expect(await screen.findByText(/Keeping the last 30 runs of each item for 90 days\./)).toBeInTheDocument()
  expect(await screen.findByText('Showing 12 of 71 runs')).toBeInTheDocument()

  const filters = screen.getByRole('tablist', { name: 'Filter by result' })
  expect(within(filters).getByRole('tab', { name: 'All 71' })).toHaveAttribute('aria-selected', 'true')
  await userEvent.click(within(filters).getByRole('tab', { name: /^Failed/ }))
  expect(within(filters).getByRole('tab', { name: /^Failed/ })).toHaveAttribute('aria-selected', 'true')
  expect(await screen.findByText('Showing 2 of 2 runs')).toBeInTheDocument()
  expect(screen.getAllByText('Drive usb-archive (label HB-ARCHIVE) not found').length).toBeGreaterThan(0)
})

test('filters by item', async () => {
  mockApi()
  renderPage(<History />)
  const item = await screen.findByRole('combobox', { name: 'Item' })
  expect(item).toHaveTextContent('All items')
  await userEvent.click(item)
  await userEvent.click(await screen.findByRole('option', { name: 'ha-config' }))
  expect(item).toHaveTextContent('ha-config')
  await vi.waitFor(() => expect(vi.mocked(fetch).mock.calls.map(([u]) => String(u))).toContain('api/v1/runs?item_id=it5&limit=12'))
})

describe('empty states', () => {
  const none = { runs: [], total: 0, counts: { success: 0, warning: 0, failure: 0, running: 0 } }
  afterEach(() => i18n.changeLanguage('en'))

  test('nothing ran yet: says so and points to the Dashboard', async () => {
    mockApi({ 'runs?limit=12': none })
    renderPage(<History />)
    expect(await screen.findByRole('heading', { name: 'Nothing has run yet' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to the Dashboard' })).toHaveAttribute('href', '/')
  })

  test('nothing ran yet, in Dutch', async () => {
    await i18n.changeLanguage('nl')
    mockApi({ 'runs?limit=12': none })
    renderPage(<History />)
    expect(await screen.findByRole('heading', { name: 'Er is nog niets gelopen' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Naar het overzicht' })).toHaveAttribute('href', '/')
  })

  test('a filter that matches nothing offers to show all runs', async () => {
    mockApi({ 'runs?status=warning&limit=12': { ...none, counts: { success: 60, warning: 0, failure: 2, running: 1 } } })
    renderPage(<History />)
    await userEvent.click(await screen.findByRole('tab', { name: /^Warning/ }))
    expect(await screen.findByRole('heading', { name: 'No runs match this filter' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show all runs' }))
    expect(screen.getByRole('tab', { name: /^All/ })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByText('Showing 12 of 71 runs')).toBeInTheDocument()
  })

  test('a filter that matches nothing, in Dutch', async () => {
    await i18n.changeLanguage('nl')
    mockApi({ 'runs?status=warning&limit=12': { ...none, counts: { success: 60, warning: 0, failure: 2, running: 1 } } })
    renderPage(<History />)
    await userEvent.click(await screen.findByRole('tab', { name: /^Waarschuwing/ }))
    expect(await screen.findByRole('heading', { name: 'Geen runs voor deze filter' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Alle runs tonen' })).toBeInTheDocument()
  })
})

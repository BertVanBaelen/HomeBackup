import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '@/i18n'
import { api, mockApi, renderPage } from '@/test/render'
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

describe('compressed runs', () => {
  const page = api['runs?limit=12'] as { runs: object[]; total: number; counts: object }
  const run = (id: string, over: object) => ({
    id, item_id: 'it5', trigger: 'scheduled', status: 'success', started: '2026-11-10T01:30:00+01:00', ended: '2026-11-10T01:32:00+01:00',
    files: null, bytes: 1288490188, source_bytes: 5368709120, deleted: null, exit_code: 0, message: null, ...over,
  })
  const show = (runs: object[]) => {
    mockApi({ 'runs?limit=12': { ...page, runs, total: runs.length } })
    renderPage(<History />)
  }

  test('show the archive size, and "about N %" only when the source size is known', async () => {
    show([run('it5-a', {}), run('it5-b', { source_bytes: null, started: '2026-11-09T01:30:00+01:00' })])
    expect((await screen.findAllByText('Archive · 1.2 GB · about 24 %')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Archive · 1.2 GB').length).toBeGreaterThan(0)
    expect(screen.queryByText(/0 files/)).not.toBeInTheDocument()
  })

  test('a failed run shows nothing copied, not the size of the thrown-away partial file', async () => {
    show([run('it5-c', { status: 'failure', exit_code: 2, message: { code: 'archive_no_space', params: {} } })])
    expect((await screen.findAllByText('The target ran out of space while writing the archive. The previous archive is untouched.')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Nothing copied').length).toBeGreaterThan(0)
    expect(screen.queryByText(/Archive ·/)).not.toBeInTheDocument()
  })
})

describe('restore', () => {
  const page = api['runs?limit=12'] as { total: number; counts: object }
  const run = (id: string, over: object) => ({
    id, item_id: 'it5', kind: 'backup', trigger: 'scheduled', status: 'success', started: '2026-11-10T01:30:00+01:00',
    ended: '2026-11-10T01:32:00+01:00', files: 3, bytes: 100, deleted: null, exit_code: 0, message: null, ...over,
  })
  const record = (id: string, over: object) => run(id, { item_id: 'tg3', kind: 'restore', trigger: 'manual', files: null, bytes: null, ...over })
  const show = () => {
    mockApi({
      'runs?limit=12': { ...page, total: 5, restorable: ['good'], runs: [
        run('good', {}), run('older', { started: '2026-11-09T01:30:00+01:00' }), run('gone', { item_id: 'it99' }),
        record('restore-1', {}), record('restore-2', { trigger: 'dry_run' }),
      ] },
      'targets/tg3/restore': [],
    })
    renderPage(<History />)
  }

  test('only the newest good run of an item can be restored', async () => {
    show()
    const rows = await screen.findAllByRole('listitem')
    expect(rows).toHaveLength(5)
    const [good, older, gone, restore, dry] = rows
    // beside the row's link, never inside it
    await within(good).findByRole('button', { name: /^Restore ha-config, / })
    for (const link of within(good).getAllByRole('link')) expect(within(link).queryByRole('button')).not.toBeInTheDocument()
    const off = within(older).getByRole('button', { name: /^Restore ha-config, / })
    expect(off).toHaveAttribute('aria-disabled', 'true')
    expect(within(older).queryByText(/Only the newest good run/)).not.toBeInTheDocument()
    await userEvent.click(off)
    expect(within(older).getByRole('status')).toHaveTextContent(
      'Only the newest good run of an item can be restored: the backup holds the latest state.')
    expect(off).toHaveAccessibleDescription(/Only the newest good run/)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    for (const row of [gone, restore, dry]) expect(within(row).queryByRole('button')).not.toBeInTheDocument()
  })

  test('the button opens the dialog of the row item\'s target', async () => {
    show()
    const [good] = await screen.findAllByRole('listitem')
    const button = await within(good).findByRole('button', { name: /^Restore ha-config, / })
    expect(button).not.toHaveAttribute('aria-disabled')
    await userEvent.click(button)
    expect(await screen.findByRole('dialog', { name: 'Restore from nas-backup' })).toBeInTheDocument()
  })

  test('a restore record is labelled and carries the target\'s name', async () => {
    show()
    const [, , , restore, dry] = await screen.findAllByRole('listitem')
    expect((await within(restore).findAllByText('nas-backup')).length).toBeGreaterThan(0)
    expect(within(restore).getAllByText('Restore').length).toBeGreaterThan(0)
    expect(within(dry).getAllByText(/Restore, dry run/).length).toBeGreaterThan(0)
  })
})

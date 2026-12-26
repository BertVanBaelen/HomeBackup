import { act, fireEvent, screen, within } from '@testing-library/react'
import i18n from '@/i18n'
import type { ItemView } from '@/api/client'
import { api, mockApi, renderPage } from '@/test/render'
import { Dashboard } from './Dashboard'

beforeAll(() => i18n.changeLanguage('en'))

test('shows the running card, the overdue item and every backup item as designed', async () => {
  mockApi()
  renderPage(<Dashboard />)
  const running = await screen.findByRole('region', { name: 'Running now' })
  expect(within(running).getByRole('heading', { name: 'music-to-nas' })).toBeInTheDocument()
  expect(within(running).getByText('/media/music → nas-backup/music')).toBeInTheDocument()
  expect(within(running).getByRole('progressbar', { name: 'Progress of music-to-nas' })).toHaveAttribute(
    'aria-valuenow', String(Math.floor((api.status as { running: { percent: number }[] }).running[0].percent)))

  const attention = screen.getByRole('region', { name: 'Needs attention' })
  expect(within(attention).getByText('No successful run for 16 days')).toBeInTheDocument()
  expect(within(attention).getByText(/Sun 8 Nov, 04:00 · Drive usb-archive \(label HB-ARCHIVE\) not found\./)).toBeInTheDocument()

  for (const name of ['ha-backups', 'immich-full-monthly', 'immich-recent', 'ha-config']) {
    expect(screen.getAllByRole('link', { name }).length).toBeGreaterThan(0)
  }
  expect(screen.getAllByRole('img', { name: 'Last 14 runs: 12 succeeded, 2 failed' }).length).toBeGreaterThan(0)
  expect(screen.getAllByText('Sundays at 04:00').length).toBeGreaterThan(0)
  expect(screen.getAllByText('mirror · deletes').length).toBeGreaterThan(0)
})

test('queued items show their place in the queue', async () => {
  mockApi({ status: { ...api.status as object, queue: ['it1', 'it5'] } })
  renderPage(<Dashboard />)
  expect((await screen.findAllByText('Queued · #1')).length).toBeGreaterThan(0)
  expect(screen.getAllByText('Queued · #2').length).toBeGreaterThan(0)
  expect(screen.getAllByRole('button', { name: 'Run ha-config now' })[0]).toBeDisabled()
})

test('Run now needs a hold: a short click does nothing, a full hold starts the run', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const calls = mockApi()
  renderPage(<Dashboard />)
  const [button] = await screen.findAllByRole('button', { name: 'Run ha-config now' })

  fireEvent.pointerDown(button, { button: 0 })
  fireEvent.pointerUp(button)
  await act(() => vi.advanceTimersByTimeAsync(1500))
  expect(calls.map((c) => c.call)).toEqual([])

  fireEvent.pointerDown(button, { button: 0 })
  await act(() => vi.advanceTimersByTimeAsync(1500))
  fireEvent.pointerUp(button)
  await act(() => vi.advanceTimersByTimeAsync(50))
  expect(calls.map((c) => c.call)).toEqual(['POST items/it5/run'])
  vi.useRealTimers()
})

describe('first-run guide', () => {
  const quiet = { ...api.status as object, running: [], attention: [], queue: [] }
  const item = (api.items as ItemView[])[4]
  const guide = () => screen.findByRole('region', { name: 'Set up your first backup' })
  const steps = async () => within(await screen.findByRole('list', { name: 'Set up your first backup' })).getAllByRole('listitem')
  afterEach(() => i18n.changeLanguage('en'))

  test('fresh install: three steps, the first one active', async () => {
    mockApi({ status: quiet, items: [], targets: [] })
    renderPage(<Dashboard />)
    expect(await guide()).toHaveTextContent('There are no backup items yet.')
    const [target, add, dry] = await steps()
    expect(target).toHaveAttribute('aria-current', 'step')
    expect(within(target).getByRole('link', { name: 'Add a target' })).toHaveAttribute('href', '/targets/new')
    expect(within(add).getByRole('link', { name: 'Add a backup item' })).toHaveAttribute('href', '/items/new')
    expect(within(dry).getByRole('link', { name: 'Run a dry run' })).toBeInTheDocument()
    expect(screen.queryByText('Done')).not.toBeInTheDocument()
  })

  test('fresh install in Dutch', async () => {
    await i18n.changeLanguage('nl')
    mockApi({ status: quiet, items: [], targets: [] })
    renderPage(<Dashboard />)
    expect(await screen.findByRole('region', { name: 'Je eerste back-up instellen' })).toHaveTextContent('Er zijn nog geen back-upitems.')
    expect(screen.getByRole('link', { name: 'Een doel toevoegen' })).toHaveAttribute('href', '/targets/new')
    expect(screen.getByRole('link', { name: 'Een back-upitem toevoegen' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Een proefrun doen' })).toBeInTheDocument()
  })

  test('target only: the first step is done and the second active', async () => {
    mockApi({ status: quiet, items: [] })
    renderPage(<Dashboard />)
    const [target, add] = await steps()
    expect(target).toHaveTextContent('Done')
    expect(target).not.toHaveAttribute('aria-current')
    expect(add).toHaveAttribute('aria-current', 'step')
  })

  test('target and item but no run yet: the dry run is next and opens the item', async () => {
    mockApi({ status: quiet, items: [{ ...item, last_run: null, recent: [] }] })
    renderPage(<Dashboard />)
    const [, add, dry] = await steps()
    expect(add).toHaveTextContent('Done')
    expect(dry).toHaveAttribute('aria-current', 'step')
    expect(within(dry).getByRole('link', { name: 'Run a dry run' })).toHaveAttribute('href', `/items/${item.id}`)
    expect(screen.getAllByRole('link', { name: item.name }).length).toBeGreaterThan(0)
  })

  test('existing install after an upgrade: no guide', async () => {
    mockApi()
    renderPage(<Dashboard />)
    expect(await screen.findByRole('heading', { name: 'Backup items' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Set up your first backup' })).not.toBeInTheDocument()
  })

  test('after the first dry run the guide is gone', async () => {
    mockApi({ status: quiet, items: [{ ...item, last_run: { ...item.last_run!, trigger: 'dry_run' } }] })
    renderPage(<Dashboard />)
    expect((await screen.findAllByRole('link', { name: item.name })).length).toBeGreaterThan(0)
    expect(screen.queryByRole('region', { name: 'Set up your first backup' })).not.toBeInTheDocument()
  })
})

describe('what the last good run left on the target', () => {
  const quiet = { ...api.status as object, running: [], attention: [], queue: [] }
  const GB = 1024 ** 3
  const base = (api.items as ItemView[])[4]
  const show = (stored: ItemView['stored']) => mockApi({ status: quiet, items: [{ ...base, stored }] })
  const at = '2026-11-08T01:30:00+01:00'
  afterEach(() => i18n.changeLanguage('en'))

  // the table row (laptop) and the card (phone) are both in the page; CSS shows one of them
  test('a compressed item shows the archive, its share of the original and the day, in both layouts', async () => {
    show({ kind: 'archive', bytes: Math.round(1.2 * GB), source_bytes: 5 * GB, at })
    renderPage(<Dashboard />)
    expect(await screen.findAllByText('On target: 1.2 GB · about 24 % of the original · Sun 8 Nov')).toHaveLength(2)
  })

  test.each([null, 0])('an archive without a source size (%s) shows no percentage', async (source_bytes) => {
    show({ kind: 'archive', bytes: Math.round(1.2 * GB), source_bytes, at })
    renderPage(<Dashboard />)
    expect(await screen.findAllByText('On target: 1.2 GB · Sun 8 Nov')).toHaveLength(2)
    expect(screen.queryByText(/of the original/)).not.toBeInTheDocument()
  })

  test('a synchronised item says synchronised, never the size of the folder', async () => {
    show({ kind: 'synced', bytes: 5 * GB, source_bytes: null, at })
    renderPage(<Dashboard />)
    expect(await screen.findAllByText('Synchronised: 5 GB · Sun 8 Nov')).toHaveLength(2)
    expect(screen.queryByText(/On target/)).not.toBeInTheDocument()
  })

  test('the run of today reads Today', async () => {
    show({ kind: 'synced', bytes: 5 * GB, source_bytes: null, at: '2026-11-10T01:30:00+01:00' })
    renderPage(<Dashboard />)
    expect(await screen.findAllByText('Synchronised: 5 GB · Today')).toHaveLength(2)
  })

  test('no stored size: no line, and never 0 B', async () => {
    show(null)
    renderPage(<Dashboard />)
    expect((await screen.findAllByRole('link', { name: base.name })).length).toBeGreaterThan(0)
    expect(screen.queryByText(/On target|Synchronised/)).not.toBeInTheDocument()
    expect(screen.queryByText(/0 B/)).not.toBeInTheDocument()
  })

  test('in Dutch', async () => {
    await i18n.changeLanguage('nl')
    show({ kind: 'archive', bytes: Math.round(1.2 * GB), source_bytes: 5 * GB, at })
    renderPage(<Dashboard />)
    expect(await screen.findAllByText('Op het doel: 1,2 GB · ongeveer 24 % van het origineel · zo 8 nov')).toHaveLength(2)
  })

  test('in Dutch, synchronised and an archive without a percentage', async () => {
    await i18n.changeLanguage('nl')
    mockApi({ status: quiet, items: [
      { ...base, stored: { kind: 'synced', bytes: 5 * GB, source_bytes: null, at } },
      { ...base, id: 'x2', name: 'second', stored: { kind: 'archive', bytes: Math.round(1.2 * GB), source_bytes: null, at } },
    ] })
    renderPage(<Dashboard />)
    expect(await screen.findAllByText('Gesynchroniseerd: 5 GB · zo 8 nov')).toHaveLength(2)
    expect(screen.getAllByText('Op het doel: 1,2 GB · zo 8 nov')).toHaveLength(2)
  })
})

test('a config file that cannot be used is announced on top of the dashboard', async () => {
  mockApi({ config: { path: '/config/homebackup.yaml', valid: false, items: 0, targets: 0, error: 'x',
    message: { code: 'config_newer', params: { found: 9, supported: 1 } } } })
  renderPage(<Dashboard />)
  expect(await screen.findByRole('alert')).toHaveTextContent(/written by a newer HomeBackup/)
})

test('a valid config file shows no alert', async () => {
  mockApi()
  renderPage(<Dashboard />)
  await screen.findByRole('region', { name: 'Running now' })
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

describe('cloud and data leaving', () => {
  const quiet = { ...api.status as object, running: [], attention: [], queue: [] }
  const base = (api.items as ItemView[])[4]
  const leaving = (state: string) => ({ where: 'h/b', state: state as 'needed', at: null, warnings: [] })
  afterEach(() => i18n.changeLanguage('en'))

  test('an item that waits for acceptance, or is pending, says so and links to the plan preview', async () => {
    mockApi({ status: quiet, items: ['needed', 'pending', 'note', 'acknowledged', null].map((state, n) =>
      ({ ...base, id: `x${n}`, name: `item ${n}`, leaving: state && leaving(state) })) })
    renderPage(<Dashboard />)
    const waits = await screen.findAllByRole('link', { name: 'Scheduled runs wait until you accept that this data leaves your network' })
    const confirm = screen.getAllByRole('link', { name: 'Sends sensitive data out of your network: please confirm' })
    for (const [links, id] of [[waits, 'x0'], [confirm, 'x1']] as const) {
      expect(links).toHaveLength(2) // laptop row and phone card
      for (const l of links) expect(l).toHaveAttribute('href', `/items/${id}/plan`)
    }
  })

  test('a held item shows that it waits instead of a next run time; a pending one keeps its time', async () => {
    mockApi({ status: quiet, items: ['needed', 'pending'].map((state, n) =>
      ({ ...base, id: `x${n}`, name: `item ${n}`, leaving: leaving(state), ...(state === 'needed' && { next_run: null }) })) })
    renderPage(<Dashboard />)
    const row = async (name: string) => within((await screen.findAllByRole('link', { name }))[0].closest('li')!)
    const held = await row('item 0')
    expect(held.getAllByText('Waiting for your acceptance')).toHaveLength(2) // laptop column and phone line
    expect(held.queryByText(/Tomorrow/)).not.toBeInTheDocument()
    const pending = await row('item 1')
    expect(pending.getByText('Tomorrow, 01:30')).toBeInTheDocument()
    expect(pending.getByText('Next Tomorrow, 01:30')).toBeInTheDocument()
  })

  test('in Dutch', async () => {
    await i18n.changeLanguage('nl')
    mockApi({ status: quiet, items: [{ ...base, leaving: leaving('needed') }] })
    renderPage(<Dashboard />)
    expect(await screen.findAllByRole('link', { name: 'Geplande runs wachten tot je aanvaardt dat deze gegevens je netwerk verlaten' }))
      .toHaveLength(2)
  })

  test('a disabled item reads disabled, also when nobody accepted yet', async () => {
    mockApi({ status: quiet, items: [{ ...base, enabled: false, next_run: null, leaving: leaving('needed') }] })
    renderPage(<Dashboard />)
    expect((await screen.findAllByRole('link', { name: base.name })).length).toBeGreaterThan(0)
    expect(screen.queryByText('Waiting for your acceptance')).not.toBeInTheDocument()
  })

  test('a cloud item that is still preparing shows no 0 B / 0 B', async () => {
    const cloud = { ...(api.targets as object[])[2], id: 'tg8', name: 'r2', kind: 'cloud', provider: 'cloudflare' }
    const running = { run_id: base.last_run!.id, percent: 0, bytes_done: 0, bytes_total: 0, speed: 0, eta_s: 0 }
    mockApi({ status: { ...quiet, running: [running] }, targets: [cloud],
      items: [{ ...base, target_id: 'tg8', last_run: { ...base.last_run!, status: 'running' } }] })
    renderPage(<Dashboard />)
    expect(await screen.findByText('Preparing the upload…')).toBeInTheDocument()
    expect(screen.queryByText(/0 B/)).not.toBeInTheDocument()
  })

  test('a cloud item shows no size of the target and never 0 B', async () => {
    const cloud = { ...(api.targets as object[])[2], id: 'tg8', name: 'r2', kind: 'cloud', provider: 'cloudflare' }
    mockApi({ status: quiet, targets: [cloud], items: [{
      ...base, target_id: 'tg8', last_run: { ...base.last_run!, bytes: 0, message: null },
      stored: { kind: 'synced', bytes: 5 * 1024 ** 3, source_bytes: null, at: '2026-11-08T01:30:00+01:00' },
    }] })
    renderPage(<Dashboard />)
    expect((await screen.findAllByRole('link', { name: base.name })).length).toBeGreaterThan(0)
    expect(screen.queryByText(/On target|Synchronised|0 B/)).not.toBeInTheDocument()
  })
})

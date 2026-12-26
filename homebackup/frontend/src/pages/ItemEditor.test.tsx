import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '@/i18n'
import { api, mockApi, renderPage } from '@/test/render'
import { ItemEditor } from './ItemEditor'

beforeAll(() => i18n.changeLanguage('en'))

const it5 = { path: '/items/:id', url: '/items/it5' }
const writes = (calls: { call: string }[]) => calls.filter((c) => c.call !== 'POST items/check')
const choose = async (label: string, option: string) => {
  await userEvent.click(screen.getByLabelText(label))
  await userEvent.click(await screen.findByRole('option', { name: option }))
}

test('loads an existing item into the form with its next runs and checks', async () => {
  mockApi()
  renderPage(<ItemEditor />, it5)
  expect(await screen.findByLabelText('Name')).toHaveValue('ha-config')
  expect(screen.getByRole('heading', { level: 1, name: 'ha-config' })).toBeInTheDocument()
  expect(screen.getByText('Edit item · Generic rsync')).toBeInTheDocument()
  expect(screen.getByLabelText('Source folder')).toHaveValue('/homeassistant')
  expect(screen.getByLabelText('Target')).toHaveTextContent('nas-backup · SMB share')
  expect(screen.getByRole('switch', { name: 'Enabled' })).toHaveAttribute('aria-checked', 'true')
  expect(screen.getByRole('button', { name: /Generic rsync/ })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByLabelText('On success')).toHaveTextContent('Default · script.backup_ok')
  expect(screen.getByRole('radio', { name: 'Every day' })).toBeChecked()
  expect(screen.getByLabelText('At')).toHaveValue('01:30')
  expect(screen.getByText('Daily at 01:30 · Europe/Brussels')).toBeInTheDocument()
  expect(screen.queryByText('Immich mode')).not.toBeInTheDocument()

  const next = await screen.findByRole('list', { name: 'Next 5 runs' })
  expect(within(next).getAllByRole('listitem')).toHaveLength(5)
  expect(within(next).getByText('Wed 11 Nov 2026 · 01:30')).toBeInTheDocument()
  expect(screen.getByText('Free space 412 GB, minimum 10 GB')).toBeInTheDocument()
  expect(within(screen.getByRole('list', { name: 'Folders that will sync' })).getByText('/homeassistant/')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Preview plan' })).toHaveAttribute('href', '/items/it5/plan')
})

test('shows each overlap finding and says when the run is blocked', async () => {
  const check = api['POST items/check'] as { checks: unknown[] }
  mockApi({ 'POST items/check': { ...check, checks: [
    { level: 'error', message: { code: 'overlap_delete', params: { item: 'ha-backups', dest: '/homeassistant' } } },
    { level: 'warning', message: { code: 'overlap_shared', params: { item: 'photos', dest: '/media' } } },
  ] } })
  renderPage(<ItemEditor />, it5)
  expect(await screen.findByText('Overlaps with other items')).toBeInTheDocument()
  expect(screen.getAllByText('Deleting on the target would remove files of ha-backups in /homeassistant.').length).toBeGreaterThan(0)
  expect(screen.getAllByText('Shares /media with photos.').length).toBeGreaterThan(0)
  expect(screen.getByText('This item will not run until the overlap is resolved.')).toBeInTheDocument()
})

test('Save sends the edited item with PUT and goes back to the dashboard', async () => {
  const calls = mockApi()
  renderPage(<ItemEditor />, it5)
  fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'ha-config-2' } })
  await choose('On failure', 'None')
  await choose('On warning', 'script.notify_phone')
  await choose('Target', 'usb-stick · USB drive, exFAT')
  fireEvent.click(screen.getByRole('switch', { name: 'Enabled' }))
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await screen.findByText('navigated away')
  expect(writes(calls)).toEqual([{
    call: 'PUT items/it5',
    body: {
      ...(api['items/it5'] as object), name: 'ha-config-2', enabled: false, target_id: 'tg1',
      hooks: { on_success: null, on_warning: 'script.notify_phone', on_failure: '' },
    },
  }])
})

test('picking Every week and a day saves the matching cron', async () => {
  const calls = mockApi()
  renderPage(<ItemEditor />, it5)
  await userEvent.click(await screen.findByRole('radio', { name: 'Every week' }))
  await userEvent.click(screen.getByRole('button', { name: 'Wednesday' }))
  expect(screen.getByText(/Sunday and Wednesday · Europe\/Brussels$/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await screen.findByText('navigated away')
  expect(writes(calls)).toEqual([{ call: 'PUT items/it5', body: { ...(api['items/it5'] as object), schedule: '30 1 * * 0,3' } }])
})

test('Browse opens the folder tree and Use this folder sets the source', async () => {
  const calls = mockApi()
  renderPage(<ItemEditor />, it5)
  await userEvent.click(await screen.findByRole('button', { name: 'Browse' }))
  const tree = await screen.findByRole('tree', { name: 'Source folders' })
  await userEvent.click(await within(tree).findByText('/media'))
  expect(screen.getByText('Selected: /media')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Use this folder' }))
  expect(screen.getByLabelText('Source folder')).toHaveValue('/media')
  // vaul keeps the page aria-hidden in jsdom (its close animation never ends there)
  fireEvent.click(screen.getByRole('button', { name: 'Save', hidden: true }))
  await screen.findByText('navigated away')
  expect(writes(calls)).toEqual([{ call: 'PUT items/it5', body: { ...(api['items/it5'] as object), source: '/media' } }])
})

test('a 422 shows the field error next to the field', async () => {
  mockApi()
  const ok = globalThis.fetch
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => init?.method === 'PUT'
    ? new Response(JSON.stringify({ detail: [{ loc: ['body', 'schedule'], msg: 'Bad cron' }] }), { status: 422 })
    : ok(url, init)))
  renderPage(<ItemEditor />, it5)
  fireEvent.click(await screen.findByRole('button', { name: 'Save' }))
  expect(await screen.findByText('Bad cron')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('radio', { name: 'Custom (cron)' }))
  expect(screen.getByLabelText('Cron expression')).toHaveAttribute('aria-invalid', 'true')
})

test('Delete item needs a hold: a short click does nothing', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const calls = mockApi()
  renderPage(<ItemEditor />, it5)
  const button = await screen.findByRole('button', { name: 'Delete item' })

  fireEvent.pointerDown(button, { button: 0 })
  fireEvent.pointerUp(button)
  await act(() => vi.advanceTimersByTimeAsync(1500))
  expect(writes(calls)).toEqual([])

  fireEvent.pointerDown(button, { button: 0 })
  await act(() => vi.advanceTimersByTimeAsync(1500))
  fireEvent.pointerUp(button)
  await waitFor(() => expect(writes(calls).map((c) => c.call)).toEqual(['DELETE items/it5']))
  vi.useRealTimers()
})

test('a new item starts with the defaults and has no delete, preview or dry run', async () => {
  const calls = mockApi()
  renderPage(<ItemEditor />, { path: '/items/new', url: '/items/new' })
  expect(await screen.findByRole('heading', { level: 1, name: 'New item' })).toBeInTheDocument()
  expect(screen.getByRole('radio', { name: 'Every day' })).toBeChecked()
  expect(screen.getByLabelText('At')).toHaveValue('03:00')
  expect(screen.getByLabelText('Target')).toHaveTextContent('usb-stick · USB drive, exFAT')
  expect(screen.queryByRole('button', { name: 'Delete item' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Dry run' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await screen.findByText('navigated away')
  expect(writes(calls).map((c) => c.call)).toEqual(['POST items'])
})

test('Immich: the hint is accurate and deleting is only offered in Full mode', async () => {
  mockApi({ types: [{ id: 'immich', name: 'Immich', version: '1', builtin: true, error: null }] })
  renderPage(<ItemEditor />, { path: '/items/:id', url: '/items/it4' })
  expect(await screen.findByText(/always copied in full\. Everything else is limited to the window/)).toBeInTheDocument()
  expect(screen.getByText(/UPLOAD_LOCATION/)).toBeInTheDocument()
  expect(screen.getByRole('switch', { name: /Delete files on the target/ })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: /Full/ }))
  expect(screen.queryByRole('switch', { name: /Delete files on the target/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /turn on/i })).toBeInTheDocument()
})

test.each([
  ['en', 'No backup types are loaded', 'Open Settings'],
  ['nl', 'Er zijn geen back-uptypes geladen', 'Naar Instellingen'],
])('with no backup types the editor points to Settings (%s)', async (lng, title, link) => {
  await i18n.changeLanguage(lng)
  mockApi({ types: [] })
  renderPage(<ItemEditor />, { path: '/items/new', url: '/items/new' })
  expect(await screen.findByRole('heading', { name: title })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: link })).toHaveAttribute('href', '/settings')
  await i18n.changeLanguage('en')
})

describe('Compress', () => {
  const it5item = api['items/it5'] as object
  const latest = /Only the latest archive is kept/
  const live = /Files that change while the archive is written/
  const compress = () => screen.getByRole('switch', { name: 'Compress' })

  test('the switch follows Delete; turning it on shows the latest-only and live-file notes and saves compress', async () => {
    const calls = mockApi()
    renderPage(<ItemEditor />, it5)
    await screen.findByLabelText('Name')
    const del = screen.getByText('Delete files on the target that are gone from the source')
    expect(del.compareDocumentPosition(compress()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(compress()).toHaveAttribute('aria-checked', 'false')
    expect(compress()).toBeEnabled()
    expect(screen.queryByText(latest)).not.toBeInTheDocument()

    await userEvent.click(compress())
    expect(compress()).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByText(latest)).toBeVisible()
    expect(screen.getByText(live)).toBeVisible()
    expect(compress()).toHaveAccessibleDescription(latest)
    expect(compress()).toHaveAccessibleDescription(live)

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByText('navigated away')
    expect(writes(calls)).toEqual([{ call: 'PUT items/it5', body: { ...it5item, compress: true } }])
  })

  test('an Immich item cannot compress, and the reason is on screen', async () => {
    mockApi({ types: [{ id: 'immich', name: 'Immich', version: '1', builtin: true, error: null }] })
    renderPage(<ItemEditor />, { path: '/items/:id', url: '/items/it4' })
    const reason = await screen.findByText('Compress only works for the built-in rsync type, not for immich.')
    expect(compress()).toBeDisabled()
    expect(reason).toBeVisible()
    expect(compress()).toHaveAccessibleDescription(/not for immich/)
  })

  test('with Delete on the switch is off and says why; a compressed item can still be turned off', async () => {
    mockApi({ 'items/it5': { ...it5item, delete: true } })
    renderPage(<ItemEditor />, it5)
    expect(await screen.findByText(/Compress cannot be combined with deleting on the target/)).toBeVisible()
    expect(compress()).toBeDisabled()
    expect(compress()).toHaveAttribute('aria-checked', 'false')
  })

  test('a switch that is already on stays usable when the item stops being eligible', async () => {
    mockApi({ 'items/it5': { ...it5item, delete: true, compress: true } })
    renderPage(<ItemEditor />, it5)
    expect(await screen.findByText(/Compress cannot be combined with deleting on the target/)).toBeVisible()
    expect(compress()).toBeEnabled()
    await userEvent.click(compress())
    expect(compress()).toHaveAttribute('aria-checked', 'false')
    expect(screen.queryByText(latest)).not.toBeInTheDocument()
  })

  test('a FAT32 target disables it and names exFAT or ext4', async () => {
    const targets = api.targets as { id: string }[]
    const fat = { ...targets[0], id: 'tg9', name: 'old-stick', filesystem: 'vfat' }
    mockApi({ targets: [...targets, fat] })
    renderPage(<ItemEditor />, it5)
    await screen.findByLabelText('Name')
    expect(compress()).toBeEnabled()
    await choose('Target', 'old-stick · USB drive, FAT32')
    expect(compress()).toBeDisabled()
    expect(screen.getByText(/old-stick is formatted as vfat \(FAT32\).*exFAT or ext4/)).toBeVisible()
  })

  test('a source under /media gets the "barely compresses" note and can still be saved', async () => {
    const check = api['POST items/check'] as { checks: unknown[] }
    const calls = mockApi({
      'items/it5': { ...it5item, source: '/media/photos', compress: true },
      'POST items/check': { ...check, checks: [...check.checks, { level: 'warning', message: { code: 'compress_media', params: {} } }] },
    })
    renderPage(<ItemEditor />, it5)
    expect(await screen.findByText(/Photos, videos and Home Assistant backups are already compressed/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByText('navigated away')
    expect(writes(calls).map((c) => c.call)).toEqual(['PUT items/it5'])
  })

  test.each([
    ['compress_type', { type: 'immich' }, 'Compress only works for the built-in rsync type, not for immich.'],
    ['compress_delete', {}, 'Compress cannot be combined with deleting on the target. A single archive has no files to delete.'],
    ['compress_vfat', { filesystem: 'vfat', target: 'old-stick' }, /old-stick is formatted as vfat/],
  ])('a refused save (422 %s) shows the translated message, not the code', async (code, params, text) => {
    mockApi()
    const ok = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => init?.method === 'PUT'
      ? new Response(JSON.stringify({ detail: { code, params } }), { status: 422 })
      : ok(url, init)))
    renderPage(<ItemEditor />, it5)
    fireEvent.click(await screen.findByRole('button', { name: 'Save' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(text)
    expect(alert).not.toHaveTextContent(code)
  })
})

describe('cloud target', () => {
  const it5item = api['items/it5'] as object
  const targets = api.targets as object[]
  const cloud = { ...(targets[2] as object), id: 'tg8', name: 'r2', kind: 'cloud', protocol: null, host: null, share: null, provider: 'cloudflare', bucket: 'my-backups' }
  const box = { ...cloud, id: 'tg9', name: 'box', provider: 'hetzner_storagebox' }
  const onCloud = { ...it5item, target_id: 'tg8' }
  const where = '0123.r2.cloudflarestorage.com/my-backups'
  const leaving = (state: string) => ({
    where, state, at: null,
    warnings: [{ level: 'error', message: { code: 'leaving_homeassistant', params: { cloud: 1 } } }],
  })
  const check = (state: string) => ({ ...(api['POST items/check'] as object), leaving: leaving(state) })
  const mock = (more: Record<string, unknown> = {}) => mockApi({
    targets: [...targets, cloud, box], 'items/it5': onCloud, 'POST items/check': check('needed'), 'PUT items/it5': onCloud, ...more,
  })
  const hold = async (name: string) => {
    const button = await screen.findByRole('button', { name })
    fireEvent.pointerDown(button, { button: 0 })
    await act(() => vi.advanceTimersByTimeAsync(1500))
    fireEvent.pointerUp(button)
  }
  afterEach(() => vi.useRealTimers())

  test('delete and compress are off and say why; the target names its provider', async () => {
    mock()
    renderPage(<ItemEditor />, it5)
    const del = await screen.findByRole('switch', { name: /Delete files on the target/ })
    const compress = screen.getByRole('switch', { name: 'Compress' })
    for (const s of [del, compress]) {
      expect(s).toBeDisabled()
      expect(s).toHaveAttribute('aria-checked', 'false')
    }
    expect(del).toHaveAccessibleDescription(/copy-only/)
    expect(compress).toHaveAccessibleDescription(/Compress does not work with cloud targets/)
    expect(screen.queryByRole('button', { name: /turn on/i })).not.toBeInTheDocument()
    expect(screen.getByLabelText('Target')).toHaveTextContent('r2 · Cloudflare R2')
    await choose('Target', 'box · Storage Box')
  })

  test('an item that already has delete and compress on can switch them off', async () => {
    mock({ 'items/it5': { ...onCloud, delete: true, compress: true } })
    renderPage(<ItemEditor />, it5)
    for (const name of [/Delete files on the target/, 'Compress']) {
      const s = await screen.findByRole('switch', { name })
      expect(s).toBeEnabled()
      await userEvent.click(s)
      expect(s).toHaveAttribute('aria-checked', 'false')
      expect(s).toBeDisabled()
    }
  })

  test('the banner warns, and holding its button saves and then accepts where the data goes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const calls = mock({ 'POST items/it5/acknowledge': onCloud })
    renderPage(<ItemEditor />, it5)
    const banner = await screen.findByRole('region', { name: 'This data leaves your network' })
    expect(within(banner).getByText(/secrets\.yaml, \.storage, certificates/)).not.toHaveTextContent('--exclude')
    expect(within(banner).getByText(`Goes to ${where}`)).toBeInTheDocument()
    expect(within(banner).getByText('Not accepted yet: scheduled runs wait until you accept.')).toBeInTheDocument()
    await hold('Hold to save and accept')
    expect(await screen.findByText('navigated away')).toBeInTheDocument()
    expect(writes(calls).map((c) => c.call)).toEqual(['PUT items/it5', 'POST items/it5/acknowledge'])
    expect(writes(calls)[1]).toMatchObject({ body: { source: '/homeassistant', where } })
  })

  test('Save alone still saves, without accepting', async () => {
    const calls = mock()
    renderPage(<ItemEditor />, it5)
    await screen.findByRole('button', { name: 'Hold to save and accept' })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByText('navigated away')
    expect(writes(calls).map((c) => c.call)).toEqual(['PUT items/it5'])
  })

  test('no yes while the warning on screen is still about an earlier source', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    mock()
    renderPage(<ItemEditor />, it5)
    const button = await screen.findByRole('button', { name: 'Hold to save and accept' })
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.change(screen.getByLabelText('Source folder'), { target: { value: '/share/photos' } })
    expect(button).toBeDisabled()
    await act(() => vi.advanceTimersByTimeAsync(500))
    await waitFor(() => expect(button).toBeEnabled())
  })

  test('a note has no accept button', async () => {
    mock({ 'POST items/check': check('note') })
    renderPage(<ItemEditor />, it5)
    await screen.findByRole('region', { name: 'This data leaves your network' })
    expect(screen.queryByRole('button', { name: 'Hold to save and accept' })).not.toBeInTheDocument()
    expect(screen.queryByText(/Not accepted yet/)).not.toBeInTheDocument()
  })

  test('a failed acceptance is shown, and the next save updates the item that now exists', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const calls = mock({
      'POST items': { ...onCloud, id: 'it9' }, 'PUT items/it9': { ...onCloud, id: 'it9' },
      'POST items/it9/acknowledge': new Response(JSON.stringify({ detail: { code: 'leaving_changed', params: {} } }), { status: 409 }),
    })
    renderPage(<ItemEditor />, { path: '/items/new', url: '/items/new' })
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'new' } })
    fireEvent.change(screen.getByLabelText('Source folder'), { target: { value: '/homeassistant' } })
    fireEvent.change(screen.getByLabelText('Folder on the target'), { target: { value: 'ha' } })
    await act(() => vi.advanceTimersByTimeAsync(500))
    await hold('Hold to save and accept')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Saved, but not accepted: The item changed after this warning was shown.')
    expect(screen.queryByText('navigated away')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByText('navigated away')
    expect(writes(calls).map((c) => c.call)).toEqual(['POST items', 'POST items/it9/acknowledge', 'PUT items/it9'])
  })

  test('no second yes while the save is under way: it would create the new item twice', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const calls = mock()
    const real = fetch
    vi.stubGlobal('fetch', (url: string, init?: RequestInit) => {
      const answer = real(url, init)
      return init?.method === 'POST' && url.endsWith('/items') ? new Promise<Response>(() => {}) : answer
    })
    renderPage(<ItemEditor />, { path: '/items/new', url: '/items/new' })
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'new' } })
    fireEvent.change(screen.getByLabelText('Source folder'), { target: { value: '/homeassistant' } })
    fireEvent.change(screen.getByLabelText('Folder on the target'), { target: { value: 'ha' } })
    await act(() => vi.advanceTimersByTimeAsync(500))
    await hold('Hold to save and accept')
    expect(within(screen.getByRole('region', { name: 'This data leaves your network' })).getByRole('button')).toBeDisabled()
    expect(writes(calls).map((c) => c.call)).toEqual(['POST items'])
  })
})

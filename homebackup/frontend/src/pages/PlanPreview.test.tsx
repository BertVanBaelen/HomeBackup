import { onlineManager } from '@tanstack/react-query'
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import i18n from '@/i18n'
import { api, mockApi, renderPage, testClient } from '@/test/render'
import { PlanPreview } from './PlanPreview'

beforeAll(() => i18n.changeLanguage('en'))
const open = (url: string) => renderPage(<PlanPreview />, { path: '/items/:id/plan', url })

test('shows the four steps of the plan, the allowed programs and what the rsync flags mean', async () => {
  mockApi()
  open('/items/it5/plan')
  const steps = await screen.findByRole('list', { name: 'Steps' })
  const titles = within(steps).getAllByRole('button').map((b) => within(b).getByText(/^(Mount|Check|Copy|Unmount)/).textContent)
  expect(titles).toEqual(['Mount the target', 'Check free space', 'Copy the source', 'Unmount the target'])
  expect(screen.getByText(/rsync -rt --no-perms .* \/homeassistant\//)).toBeInTheDocument()
  expect(screen.getByText('4 steps, 4 commands. Select a step to open or close it.')).toBeInTheDocument()

  const how = screen.getByRole('region', { name: 'How commands run' })
  expect(within(how).getAllByRole('listitem').map((l) => l.textContent)).toEqual(['mount', 'umount', 'blkid', 'df', 'rsync', 'find', 'tar', 'rclone'])
  const flags = screen.getByRole('region', { name: 'What the rsync flags mean' })
  expect(within(flags).getByText('Create the target folder when it does not exist yet.')).toBeInTheDocument()
  expect(within(flags).getByText('Not used. Delete is off for this item.')).toBeInTheDocument()
  expect(screen.getByText('Steps 1, 2 and 4.')).toBeInTheDocument()
  expect(screen.getByText('Calls script.backup_ok')).toBeInTheDocument()
})

test('selecting a step opens or closes it', async () => {
  mockApi()
  open('/items/it5/plan')
  const copy = await screen.findByRole('button', { name: /Copy the source/ })
  expect(copy).toHaveAttribute('aria-expanded', 'true') // the phone default: only the copy step is open
  fireEvent.click(copy)
  expect(copy).toHaveAttribute('aria-expanded', 'false')
  const mount = screen.getByRole('button', { name: /Mount the target/ })
  expect(mount).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(mount)
  expect(mount).toHaveAttribute('aria-expanded', 'true')
})

test('a type that is not installed shows the error and blocks running', async () => {
  mockApi({ 'items/it4/plan': { steps: [], programs: [], notes: [], error: { code: 'type_not_installed', params: { type: 'immich' } } } })
  open('/items/it4/plan')
  expect(await screen.findByRole('alert')).toHaveTextContent('The type immich is not installed.')
  expect(screen.queryByRole('list', { name: 'Steps' })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Dry run' })).toBeDisabled()
  expect(screen.getByRole('button', { name: /Run now/ })).toBeDisabled()
})

test('Run now needs a hold: a short click does nothing, a full hold starts the run', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const status = api.status as { running: { run_id: string }[] }
  const calls = mockApi({ 'POST items/it5/run': { ...status, running: [{ ...status.running[0], run_id: 'it5-20261110141000' }] } })
  open('/items/it5/plan')
  await screen.findByRole('list', { name: 'Steps' })
  const button = screen.getByRole('button', { name: /Run now/ })

  fireEvent.pointerDown(button, { button: 0 })
  fireEvent.pointerUp(button)
  await act(() => vi.advanceTimersByTimeAsync(1500))
  expect(calls.map((c) => c.call)).toEqual([])

  fireEvent.pointerDown(button, { button: 0 })
  await act(() => vi.advanceTimersByTimeAsync(1500))
  fireEvent.pointerUp(button)
  await act(() => vi.advanceTimersByTimeAsync(50))
  expect(calls.map((c) => c.call)).toEqual(['POST items/it5/run'])
  expect(await screen.findByText('navigated away')).toBeInTheDocument() // to the new run's live log
  vi.useRealTimers()
})

describe('a compressed item', () => {
  const m = (code: string) => ({ code, params: {} })
  const step = (n: number, role: string | null, title: string, why: string, argv: string[], skipped = false) => ({
    n, origin: 'core', role, title: m(title), why: m(why), argv, skipped, capture: null, guard: null,
  })
  const tar = ['tar', '--force-local', '-c', '--zstd', '--totals', '-f', '-', '-C', '/homeassistant', '.']
  const plan = {
    steps: [
      step(1, 'mount', 'step_mount', 'why_mount_share', ['mount', '-t', 'cifs', '//nas.local/backup', '/mnt/tg3']),
      step(2, null, 'step_df', 'why_df', ['df', '--output=avail', '-B1', '/mnt/tg3']),
      step(3, 'sweep', 'step_sweep', 'why_sweep', []),
      step(4, 'archive', 'step_archive', 'why_archive', tar),
      step(5, 'verify', 'step_verify', 'why_verify', ['tar', '--force-local', '--zstd', '-t', '-f', '/mnt/tg3/homeassistant/it5.tar.zst.partial-1a2b3c4d']),
      step(6, 'replace', 'step_replace', 'why_replace', []),
      step(7, 'umount', 'step_umount', 'why_umount', ['umount', '/mnt/tg3']),
    ],
    programs: ['mount', 'umount', 'blkid', 'df', 'rsync', 'find', 'tar'],
    error: null,
    notes: [{ level: 'warning', message: m('compress_media') }],
  }
  const item = { ...(api['items/it5'] as object), compress: true }

  test('lists sweep, archive, verify and replace in order, each with its reason; internal steps have no command', async () => {
    mockApi({ 'items/it5': item, 'items/it5/plan': plan })
    open('/items/it5/plan')
    const steps = await screen.findByRole('list', { name: 'Steps' })
    const titles = within(steps).getAllByRole('button')
      .map((b) => within(b).getByText(/^(Mount|Check|Remove|Write|Read|Replace|Unmount)/).textContent)
    expect(titles).toEqual(['Mount the target', 'Check free space', 'Remove leftovers of earlier runs', 'Write the archive',
      'Read the archive back', 'Replace the previous archive', 'Unmount the target'])
    expect(screen.getByText('7 steps, 5 commands. Select a step to open or close it.')).toBeInTheDocument()

    for (const why of [/Removes unfinished temporary files/, /packs the source folder/, /Reads the temporary file completely/, /Renames the checked file/]) {
      expect(within(steps).getByText(why)).toBeInTheDocument()
    }
    // the internal steps say so instead of "Skipped", and show no command line
    const sweep = within(steps).getByRole('button', { name: /Remove leftovers/ })
    const replace = within(steps).getByRole('button', { name: /Replace the previous archive/ })
    for (const b of [sweep, replace]) {
      expect(within(b).getByText('Internal step')).toBeInTheDocument()
      expect(within(b).queryByText('Skipped')).not.toBeInTheDocument()
      expect(document.getElementById(b.getAttribute('aria-controls')!)!.querySelector('code')).toBeNull()
    }
    expect(within(steps).getByText(/^tar --force-local -c --zstd --totals -f - -C \/homeassistant \.$/)).toBeInTheDocument()
    expect(within(steps).getByText(/-t -f \/mnt\/tg3\/homeassistant\/it5\.tar\.zst\.partial-/)).toBeInTheDocument()
  })

  test('shows the archive name, the "barely compresses" note, and no claim that the type builds the plan', async () => {
    mockApi({ 'items/it5': item, 'items/it5/plan': plan })
    open('/items/it5/plan')
    await screen.findByRole('list', { name: 'Steps' })
    expect(screen.getByText(/replaces homeassistant\/it5\.tar\.zst on the target/)).toBeInTheDocument()
    expect(screen.getByText(/Photos, videos and Home Assistant backups are already compressed/)).toBeInTheDocument()
    expect(screen.getByText(/HomeBackup builds the whole plan itself/)).toBeInTheDocument()
    expect(screen.getByText(/tar ended with exit code 0 and the new archive passed the read-back/)).toBeInTheDocument()
    expect(screen.queryByText('rsync ended with exit code 0.')).not.toBeInTheDocument()
  })
})

describe('a cloud item', () => {
  const where = 'x.r2.cloudflarestorage.com/my-backups'
  const argv = ['rclone', 'copy', '/homeassistant', 'hb:my-backups/ha', '--config={rclone_config}', '--use-json-log', '--stats=1s',
    '--stats-log-level=NOTICE', '--contimeout=10s', '--timeout=60s', '--low-level-retries=3', '--local-no-check-updated',
    '--partial-suffix=.hb-partial', '--max-duration=6h', '--cutoff-mode=soft']
  const leaving = (state: string, at: string | null = null) => ({
    where, state, at, warnings: [{ level: 'error', message: { code: 'leaving_homeassistant', params: { cloud: 1 } } }],
  })
  const plan = (state = 'needed', at: string | null = null) => ({
    steps: [{
      n: 1, origin: 'core', role: null, title: { code: 'step_cloud_copy', params: {} },
      why: { code: 'why_cloud_copy', params: { place: where } }, argv, skipped: false, capture: null, guard: null,
    }],
    programs: ['rclone'], error: null, notes: [], leaving: leaving(state, at),
  })

  test('explains the rclone flags and results, and shows the copy step open', async () => {
    mockApi({ 'items/it5/plan': plan() })
    open('/items/it5/plan')
    const flags = await screen.findByRole('region', { name: 'What the rclone flags mean' })
    const rows = within(flags).getAllByRole('listitem')
    expect(rows.map((r) => r.querySelector('code')!.textContent)).toEqual(['--config', ...argv.slice(5)])
    for (const r of rows) expect(r.querySelector('span')?.textContent).toBeTruthy()
    expect(within(flags).getByText('Stop after the time budget of 6 h; the next run continues.')).toBeInTheDocument()
    expect(within(flags).getByText('Give up on a request after 60 seconds without any data.')).toBeInTheDocument()
    expect(screen.queryByText(/--delete/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Upload the source/ })).toHaveAttribute('aria-expanded', 'true') // on a phone too
    expect(screen.getByText('This backup does not write to the source.')).toBeInTheDocument()
    expect(screen.getByText(/HomeBackup builds the whole plan itself: one rclone copy/)).toBeInTheDocument()
    expect(screen.getByText(/rclone ended with exit code 0/)).toBeInTheDocument()
    expect(screen.getByText(/some files were uploaded and others failed/)).toBeInTheDocument()
    expect(screen.getByText(/a refused key or host key/)).toBeInTheDocument()
    expect(screen.queryByText(/rsync ended|rsync flags|mounting/)).not.toBeInTheDocument()
  })

  test('holding the banner button accepts for this item', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const calls = mockApi({ 'items/it5/plan': plan('pending') })
    open('/items/it5/plan')
    const banner = await screen.findByRole('region', { name: 'This data leaves your network' })
    expect(within(banner).getByText(/Please confirm\. This item is from before HomeBackup asked/)).toBeInTheDocument()
    const button = within(banner).getByRole('button', { name: 'Hold to accept' })
    fireEvent.pointerDown(button, { button: 0 })
    await act(() => vi.advanceTimersByTimeAsync(1500))
    expect(button).toHaveTextContent('Recording…') // nothing is recorded yet
    fireEvent.pointerUp(button)
    await act(() => vi.advanceTimersByTimeAsync(50))
    expect(calls).toEqual([{ call: 'POST items/it5/acknowledge', body: { source: '/homeassistant', where } }])
    vi.useRealTimers()
  })

  // visited before a save in the editor: what is cached is older than the item may be by now
  const revisit = (slow: string) => {
    const client = testClient()
    client.setQueryData(['plan', 'it5'], plan('needed'))
    client.setQueryData(['item', 'it5'], api['items/it5'])
    mockApi({ 'items/it5/plan': plan('needed') })
    const real = fetch
    let answer!: (r: Response) => void
    vi.stubGlobal('fetch', (url: string, init?: RequestInit) =>
      url.endsWith(slow) ? new Promise<Response>((r) => { answer = r }) : real(url, init))
    renderPage(<PlanPreview />, { path: '/items/:id/plan', url: '/items/it5/plan', client })
    return (r: Response) => answer(r)
  }

  test.each([['items/it5/plan', () => plan('needed')], ['items/it5', () => api['items/it5']]])(
    'no yes while %s is being fetched again', async (slow, body) => {
      const answer = revisit(slow)
      const button = await screen.findByRole('button', { name: 'Hold to accept' })
      expect(button).toBeDisabled()
      await act(async () => answer(new Response(JSON.stringify(body()))))
      await waitFor(() => expect(button).toBeEnabled())
    })

  test('no yes while fetching again waits for the connection', async () => {
    onlineManager.setOnline(false)
    try {
      revisit('items/it5/plan')
      expect(await screen.findByRole('button', { name: 'Hold to accept' })).toBeDisabled()
    } finally {
      onlineManager.setOnline(true)
    }
  })

  test('no yes when fetching again failed', async () => {
    const answer = revisit('items/it5/plan')
    const button = await screen.findByRole('button', { name: 'Hold to accept' })
    await act(async () => answer(new Response('{}', { status: 500 })))
    await act(() => new Promise((r) => setTimeout(r, 50)))
    expect(button).toBeDisabled()
  })

  test.each([['needed', 'waiting for your acceptance'], ['pending', 'Tomorrow, 01:30']])(
    'the next run of a %s item', async (state, when) => {
      mockApi({ items: (api.items as { id: string }[]).map((i) => (i.id === 'it5'
        ? { ...i, leaving: leaving(state), ...(state === 'needed' && { next_run: null }) } : i)) })
      open('/items/it5/plan')
      expect(await screen.findByText(`Generic rsync · next run ${when}`)).toBeInTheDocument()
    })

  test('an accepted warning says when, and has no button', async () => {
    mockApi({ 'items/it5/plan': plan('acknowledged', '2026-11-08T10:00:00+01:00') })
    open('/items/it5/plan')
    const banner = await screen.findByRole('region', { name: 'This data leaves your network' })
    expect(within(banner).getByText('You accepted this on 8 November 2026.')).toBeInTheDocument()
    expect(within(banner).queryByRole('button')).not.toBeInTheDocument()
  })

  test('a share names the rsync flags as a remedy and hides the English marker of the destination', async () => {
    mockApi({ 'items/it5/plan': { ...(api['items/it5/plan'] as object), leaving: {
      where: 'not encrypted: smb://u1.your-storagebox.de/backup', state: 'needed', at: null,
      warnings: [
        { level: 'error', message: { code: 'leaving_plaintext', params: { host: 'u1.your-storagebox.de' } } },
        { level: 'error', message: { code: 'leaving_homeassistant', params: { cloud: 0 } } },
      ],
    } } })
    open('/items/it5/plan')
    const banner = await screen.findByRole('region', { name: 'This data leaves your network' })
    expect(within(banner).getByText('Goes to smb://u1.your-storagebox.de/backup')).toBeInTheDocument()
    expect(within(banner).getByText(/without encryption\. Add seal/)).toBeInTheDocument()
    expect(within(banner).getByText(/--exclude= in the target's rsync flags \(not for an item with Compress on\)/)).toBeInTheDocument()
  })
})

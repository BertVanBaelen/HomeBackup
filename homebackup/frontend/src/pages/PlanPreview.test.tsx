import { act, fireEvent, screen, within } from '@testing-library/react'
import i18n from '@/i18n'
import { api, mockApi, renderPage } from '@/test/render'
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
  expect(within(how).getAllByRole('listitem').map((l) => l.textContent)).toEqual(['mount', 'umount', 'blkid', 'df', 'rsync', 'find', 'tar'])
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

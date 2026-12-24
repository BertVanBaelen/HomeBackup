import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { useLocation } from 'react-router'
import type { RestoreItem, RunDetail } from '@/api/client'
import i18n from '@/i18n'
import { mockApi, renderPage } from '@/test/render'
import { RestoreSheet } from './RestoreSheet'

beforeAll(() => i18n.changeLanguage('en'))
afterEach(() => i18n.changeLanguage('en'))

const GB = 1024 ** 3
const target = { id: 'tg3', name: 'nas-backup' }
const last = (status: 'success' | 'failure') => ({
  id: 'x', item_id: 'x', kind: 'backup' as const, trigger: 'scheduled' as const, status, started: '2026-11-09T01:30:00+01:00',
})
const item = (item_id: string, over: Partial<RestoreItem> = {}): RestoreItem => ({
  item_id, name: item_id, source: `/share/${item_id}`, archive: false, ticked: true,
  backup_at: '2026-11-09T01:30:00+01:00', last_run: last('success'), notes: [], space: [], copy_started: false, ...over,
})
const note = (code: string) => ({ code, params: {} })
const LIST = [
  item('docs', { notes: [note('restore_note_old_files')] }),
  item('ha', { source: '/homeassistant', ticked: false, notes: [note('restore_note_ha')], last_run: last('failure') }),
  item('immich', { source: '/media/immich', ticked: false, notes: [note('restore_note_immich')] }),
  item('own', { ticked: false, message: { code: 'restore_by_hand', params: { type: 'mine' } } }),
  item('zip', { archive: true }),
]

const space = (folder: 'destination' | 'undo' | 'staging', free: number) => ({ folder, path: `/p/${folder}`, fs: 1, need: 0, free })
const run = (over: Partial<RunDetail> = {}): RunDetail => ({
  id: 'r1', item_id: 'tg3', kind: 'restore', trigger: 'dry_run', status: 'success', started: '2026-11-10T14:09:00+01:00',
  ended: '2026-11-10T14:09:05+01:00', steps: [], restore: [], ...over,
})
const DRY = run({
  status: 'failure', message: { code: 'restore_items_failed', params: { failed: 1, total: 4 } },
  restore: [
    item('docs', { status: 'success', create: 3, replace: 2, bytes: 2048, space: [space('destination', 400 * GB), space('undo', 300 * GB)] }),
    item('ha', { status: 'failure', message: { code: 'restore_folder_missing', params: { path: 'homeassistant' } } }),
    item('immich', { status: 'success', create: 1, replace: 0, bytes: 10 }),
    item('zip', { archive: true, status: 'success', files: 5, bytes: 5000,
      space: [space('destination', 400 * GB), space('undo', 300 * GB), space('staging', 200 * GB)] }),
  ],
})

const mocks = (over: Record<string, unknown> = {}) => mockApi({
  'targets/tg3/restore': LIST,
  'POST targets/tg3/restore/dry-run': { run_id: 'r1' },
  'runs/r1': { run: DRY, log: [] },
  'POST targets/tg3/restore': { run_id: 'r2' },
  ...over,
})

function Opener({ itemId }: { itemId?: string }) {
  const [open, setOpen] = useState(true)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>open again</button>
      <RestoreSheet target={target} open={open} onClose={() => setOpen(false)} itemId={itemId} />
    </>
  )
}
const Where = () => <p data-testid="path">{useLocation().pathname}</p>
const show = (itemId?: string) => renderPage(<><Opener itemId={itemId} /><Where /></>, { path: '*' })
const box = (name: string) => screen.getByRole('checkbox', { name: new RegExp(`^${name}`) })
const entry = (name: string) => within(screen.getByRole('list', { name: 'Items' })).getByText(name, { exact: true }).closest('li')!
const dryRun = () => userEvent.click(screen.getByRole('button', { name: 'Dry run' }))
const hold = async (button: HTMLElement) => {
  fireEvent.pointerDown(button, { button: 0 })
  await act(() => new Promise((r) => setTimeout(r, 1300)))
  fireEvent.pointerUp(button)
}

test('before the dry run: ticks, notes, reasons and one main action', async () => {
  const calls = mocks()
  show()
  const dialog = await screen.findByRole('dialog', { name: 'Restore from nas-backup' })
  await within(dialog).findByRole('list', { name: 'Items' })
  expect(box('docs')).toBeChecked()
  expect(box('zip')).toBeChecked()
  expect(box('ha')).not.toBeChecked()
  expect(box('immich')).not.toBeChecked()
  expect(within(entry('docs')).getByText(/files you deleted, moved or renamed/)).toBeInTheDocument()
  expect(within(entry('ha')).getByText(/Home Assistant's own configuration/)).toBeInTheDocument()
  expect(within(entry('immich')).getByText(/database restore is the last step/)).toBeInTheDocument()
  expect(within(entry('own')).queryByRole('checkbox')).not.toBeInTheDocument()
  expect(within(entry('own')).getByText(/type mine are restored by hand/)).toBeInTheDocument()
  expect(within(entry('docs')).getByText('Backup of Yesterday')).toBeInTheDocument()
  expect(within(entry('docs')).getByText('Success')).toBeInTheDocument()
  expect(within(entry('ha')).getByText('Failed')).toBeInTheDocument()
  expect(box('ha')).toHaveAccessibleDescription(/Home Assistant's own configuration/)
  expect(within(dialog).queryByRole('button', { name: /^Restore \d/ })).not.toBeInTheDocument()

  await dryRun()
  await waitFor(() => expect(calls.map((c) => c.call)).toContain('POST targets/tg3/restore/dry-run'))
})

test('a waiting dry run says so', async () => {
  mocks({ 'runs/r1': { run: run({ status: 'running', ended: null, message: note('restore_waiting') }), log: [] } })
  show()
  await screen.findByRole('list', { name: 'Items' })
  await dryRun()
  expect(await screen.findByText(/Waiting for another run/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /^Restore \d/ })).not.toBeInTheDocument()
})

test('after the dry run: counts, free space, warnings, and a hold that posts exactly the ticked items', async () => {
  const calls = mocks()
  show()
  await screen.findByRole('list', { name: 'Items' })
  await dryRun()
  expect(await within(entry('docs')).findByText('3 new, 2 replaced, 2 KB')).toBeInTheDocument()
  expect(within(entry('docs')).getByText('Source folder: 400 GB free')).toBeInTheDocument()
  expect(within(entry('docs')).getByText('Undo folder: 300 GB free')).toBeInTheDocument()
  expect(within(entry('zip')).getByText(/^5 files, 4\.9 KB.*new and replaced cannot be told apart/)).toBeInTheDocument()
  expect(within(entry('zip')).getByText('Temporary folder: 200 GB free')).toBeInTheDocument()
  expect(within(entry('zip')).queryByText(/0 replaced/)).not.toBeInTheDocument()
  expect(within(entry('ha')).queryByRole('checkbox')).not.toBeInTheDocument()
  expect(within(entry('ha')).getByText(/homeassistant is not on the target/)).toBeInTheDocument()
  expect(screen.getByText(/also files you changed after the backup/)).toBeInTheDocument()
  expect(screen.getByText(/nothing is deleted/)).toBeInTheDocument()
  expect(screen.getByText(/scheduled backups pause/)).toBeInTheDocument()
  expect(screen.getByText('Press and hold the button to restore.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Restore 2 items' }))
    .toHaveAccessibleDescription(/Press and hold.*also files you changed/)

  expect(screen.getByRole('button', { name: 'Restore 2 items' })).toBeEnabled()
  await userEvent.click(box('immich'))
  await userEvent.click(box('docs'))
  await userEvent.click(box('zip'))
  await userEvent.click(box('immich'))
  expect(screen.getByRole('button', { name: /^Restore 0/ })).toBeDisabled()
  await userEvent.click(box('docs'))
  await userEvent.click(box('immich'))
  await hold(screen.getByRole('button', { name: 'Restore 2 items' }))
  await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/runs/r2'))
  expect(calls.find((c) => c.call === 'POST targets/tg3/restore')?.body).toEqual({ dry_run_id: 'r1', item_ids: ['docs', 'immich'] })
})

test('a refused start shows why, in the language of the page', async () => {
  mocks({ 'POST targets/tg3/restore': new Response(
    JSON.stringify({ detail: { code: 'target_busy', params: { target: 'nas-backup' } } }), { status: 409 }) })
  show()
  await screen.findByRole('list', { name: 'Items' })
  await dryRun()
  await hold(await screen.findByRole('button', { name: 'Restore 2 items' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('nas-backup is being used by a backup or a restore')
  // nothing claims a start the server refused, and the button can be tried again
  expect(screen.queryByText(/Restore started/)).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Starting restore…/ })).toBeInTheDocument()
  expect(await screen.findByRole('button', { name: 'Restore 2 items' }, { timeout: 3000 })).not.toHaveAttribute('aria-disabled')
}, 10_000)

test('while the start is on its way, nothing can be sent twice and the answer is not lost', async () => {
  mocks()
  const served = fetch
  let answer = () => {}
  const posted = vi.fn()
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') posted(url)
    if (init?.method === 'POST' && url === 'api/v1/targets/tg3/restore') await new Promise<void>((r) => { answer = r })
    return served(url, init)
  })
  show()
  await screen.findByRole('list', { name: 'Items' })
  await dryRun()
  await hold(await screen.findByRole('button', { name: 'Restore 2 items' }))
  // the hold button re-arms by itself, long before a slow server answers
  const again = await screen.findByRole('button', { name: 'Restore 2 items' }, { timeout: 3000 })
  expect(again).toHaveAttribute('aria-disabled', 'true')
  await hold(again)
  await userEvent.click(screen.getByRole('button', { name: 'Dry run again' }))
  expect(posted.mock.calls).toEqual([['api/v1/targets/tg3/restore/dry-run'], ['api/v1/targets/tg3/restore']])
  act(() => answer())
  await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/runs/r2'))
}, 15_000)

test('"Dry run again" takes the confirm away until the new dry run is in', async () => {
  mocks()
  show()
  await screen.findByRole('list', { name: 'Items' })
  await dryRun()
  await screen.findByRole('button', { name: 'Restore 2 items' })
  mocks({ 'POST targets/tg3/restore/dry-run': { run_id: 'r9' },
    'runs/r9': { run: run({ id: 'r9', status: 'running', ended: null }), log: [] } })
  await userEvent.click(screen.getByRole('button', { name: 'Dry run again' }))
  await waitFor(() => expect(screen.queryByRole('button', { name: /^Restore \d/ })).not.toBeInTheDocument())
  expect(screen.getByRole('status')).toHaveTextContent('Dry run in progress')
})

test('closing and opening again needs a new dry run', async () => {
  mocks()
  show()
  await screen.findByRole('list', { name: 'Items' })
  await dryRun()
  await screen.findByRole('button', { name: 'Restore 2 items' })
  await userEvent.click(screen.getByRole('button', { name: 'Close' }))
  fireEvent.click(screen.getByText('open again'))
  expect(await screen.findByRole('button', { name: 'Dry run' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /^Restore \d/ })).not.toBeInTheDocument()
})

test('a dry run that could not reach the target says why and offers no restore', async () => {
  mocks({ 'runs/r1': { run: run({ status: 'failure', message: { code: 'mount_failed', params: { target: 'nas-backup' } },
    restore: [item('docs', { status: null })] }), log: [] } })
  show()
  await screen.findByRole('list', { name: 'Items' })
  await dryRun()
  expect(await screen.findByText(/Could not mount nas-backup/)).toBeInTheDocument()
  expect(within(entry('docs')).queryByRole('checkbox')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /^Restore \d/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Dry run again' })).toBeInTheDocument()
})

test('with nothing that can be restored there is no dry run to offer', async () => {
  mocks({ 'targets/tg3/restore': [LIST[3]] })
  show()
  expect(await screen.findByText(/None of these items can be restored/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Dry run' })).not.toBeInTheDocument()
})

test('the item of the History row is marked', async () => {
  mocks()
  show('zip')
  await screen.findByRole('list', { name: 'Items' })
  expect(entry('zip')).toHaveAttribute('aria-current', 'true')
  expect(entry('docs')).not.toHaveAttribute('aria-current')
})

import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { RunWithLog } from '@/api/client'
import i18n from '@/i18n'
import { api, mockApi, renderPage } from '@/test/render'
import { RunDetail } from './RunDetail'

beforeAll(() => i18n.changeLanguage('en'))

const manualId = api._manual_run_id as string
const manual = api[`runs/${manualId}`] as RunWithLog
const at = (id: string) => renderPage(<RunDetail />, { path: '/runs/:id', url: `/runs/${id}` })

test('a finished manual run shows its result, steps, command and log', async () => {
  mockApi()
  at(manualId)
  expect(await screen.findByRole('heading', { name: 'ha-config' })).toBeInTheDocument()
  expect(screen.getAllByText('Success').length).toBeGreaterThan(0)
  const steps = screen.getByRole('list', { name: 'Steps that ran' })
  expect(within(steps).getAllByRole('listitem')).toHaveLength(4)
  for (const title of ['Mount the target', 'Check free space', 'Copy the source', 'Unmount the target']) {
    expect(within(steps).getByText(title)).toBeInTheDocument()
  }
  const copy = within(steps).getByRole('button', { name: /Copy the source/ })
  expect(copy).toHaveAttribute('aria-expanded', 'false')
  await userEvent.click(copy)
  expect(copy).toHaveAttribute('aria-expanded', 'true')
  expect(within(steps).getByText(/^rsync -rt .* \/homeassistant\/ \S*\/tg3\/homeassistant\/$/)).toBeVisible()

  const log = screen.getByRole('region', { name: 'Log lines' })
  expect(within(log).getAllByText('Result: success').length).toBeGreaterThan(0)
  expect(within(log).getAllByText(/^umount /).length).toBeGreaterThan(0)
})

test('log search filters lines and the level filters count them', async () => {
  const log = [...manual.log, { t: manual.log[0].t, level: 'WARN' as const, msg: 'file has vanished: "a.jpg"' },
    { t: manual.log[0].t, level: 'WARN' as const, msg: 'file has vanished: "b.jpg"' }]
  mockApi({ [`runs/${manualId}`]: { ...manual, log } })
  at(manualId)
  const filters = await screen.findByRole('tablist', { name: 'Filter the log' })
  expect(within(filters).getByRole('tab', { name: `All ${log.length}` })).toHaveAttribute('aria-selected', 'true')
  const warnings = within(filters).getByRole('tab', { name: 'Warnings 2' })
  expect(within(filters).getByRole('tab', { name: 'Errors 0' })).toBeInTheDocument()

  const region = screen.getByRole('region', { name: 'Log lines' })
  await userEvent.click(warnings)
  expect(warnings).toHaveAttribute('aria-selected', 'true')
  expect(within(region).getAllByText(/vanished/)).toHaveLength(2)
  expect(within(region).queryByText('Result: success')).not.toBeInTheDocument()

  await userEvent.click(within(filters).getByRole('tab', { name: /^All/ }))
  await userEvent.type(screen.getByRole('searchbox', { name: 'Search the log' }), 'deleted files')
  expect(within(region).getAllByText('Number of deleted files: 0')).toHaveLength(1)
  expect(within(region).queryByText('Avail')).not.toBeInTheDocument()
})

test('a seeded failure explains why and says no steps were kept', async () => {
  mockApi()
  at('it1-202611080400')
  expect(await screen.findByText('Why it failed')).toBeInTheDocument()
  expect(screen.getByText('Drive usb-archive (label HB-ARCHIVE) not found')).toBeInTheDocument()
  expect(screen.getByText('No step details were kept for this run.')).toBeInTheDocument()
  expect(screen.getByText('No log was kept for this run.')).toBeInTheDocument()
})

test('a running run shows progress and a hold-to-cancel button', async () => {
  mockApi()
  at(api._running_run_id as string)
  expect(await screen.findByRole('button', { name: /Cancel/ })).toBeInTheDocument()
  expect(await screen.findByRole('progressbar', { name: 'Progress of this run' })).toHaveAttribute('aria-valuenow', '5')
})

test('an unknown run says so and links back to History', async () => {
  mockApi()
  at('nope')
  expect(await screen.findByText('This run does not exist (anymore)')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Back to History' })).toHaveAttribute('href', '/history')
})

test('when the watched run ends, the live region says how it ended', async () => {
  const id = api._running_run_id as string
  const running = api[`runs/${id}`] as RunWithLog
  const overrides: Record<string, unknown> = {}
  mockApi(overrides)
  at(id)
  const live = await screen.findByRole('status', { name: '' })
  expect(live).toHaveTextContent('')
  overrides[`runs/${id}`] = { ...running, run: { ...running.run, status: 'success', ended: running.run.started } }
  await waitFor(() => expect(live).toHaveTextContent('The run has finished: Success'), { timeout: 4000 })
})

describe('a compressed run', () => {
  const none = { params: {}, capture: null, guard: null, skipped: false, output: [] as string[], duration_s: 1 }
  const tar = ['tar', '--force-local', '-c', '--zstd', '--totals', '-f', '-', '-C', '/homeassistant', '.']
  const steps = (archiveExit: number) => [
    { ...none, n: 1, origin: 'core', role: 'archive', title: { code: 'step_archive', params: {} }, why: { code: 'why_archive', params: {} },
      argv: tar, exit_code: archiveExit, output: ['Total bytes written: 5368709120 (5.0GiB, 61MiB/s)'] },
    { ...none, n: 2, origin: 'core', role: 'replace', title: { code: 'step_replace', params: {} }, why: { code: 'why_replace', params: {} },
      argv: [], exit_code: 0 },
  ]
  const show = (run: object, exit = 0) => {
    mockApi({ [`runs/${manualId}`]: { ...manual, run: { ...manual.run, files: null, deleted: null, steps: steps(exit), ...run } } })
    at(manualId)
  }

  test('shows the archive size and how much of the original it is', async () => {
    show({ bytes: 1288490188, source_bytes: 5368709120, exit_code: 0 })
    expect(await screen.findByText('1.2 GB')).toBeInTheDocument()
    expect(screen.getByText('Archive')).toBeInTheDocument()
    expect(screen.getByText('about 24 % of the original')).toBeInTheDocument()
    expect(screen.getByText('tar exit code 0')).toBeInTheDocument()
    expect(screen.queryByText('Copied')).not.toBeInTheDocument()
    // the internal replace step is listed like any other, with its reason in place of a command
    const list = screen.getByRole('list', { name: 'Steps that ran' })
    await userEvent.click(within(list).getByRole('button', { name: /Replace the previous archive/ }))
    expect(within(list).getByText(/Renames the checked file/)).toBeVisible()
  })

  test('shows no percentage when tar gave no source size', async () => {
    show({ bytes: 1288490188, source_bytes: null, exit_code: 0 })
    expect(await screen.findByText('1.2 GB')).toBeInTheDocument()
    expect(screen.queryByText(/about \d+ %/)).not.toBeInTheDocument()
  })

  test('tar exit 1 is a warning on the step too, and the message says the archive is not exact', async () => {
    show({ status: 'warning', bytes: 1288490188, source_bytes: 5368709120, exit_code: 1,
      message: { code: 'archive_inexact', params: { exit_code: 1 } } }, 1)
    expect(await screen.findByText('exit 1 · warning')).toBeInTheDocument()
    expect(screen.getByText('Exit 1: files changed while they were read, so the archive is not an exact copy.')).toBeInTheDocument()
  })

  test('a failed run wrote no archive, so no size is shown', async () => {
    show({ status: 'failure', bytes: 1288490188, source_bytes: null, exit_code: 2, message: { code: 'archive_no_space', params: {} } }, 2)
    expect(await screen.findByText('The target ran out of space while writing the archive. The previous archive is untouched.')).toBeInTheDocument()
    expect(screen.queryByText('Archive')).not.toBeInTheDocument()
    expect(screen.queryByText('1.2 GB')).not.toBeInTheDocument()
  })
})

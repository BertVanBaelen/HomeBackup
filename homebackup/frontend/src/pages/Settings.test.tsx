import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '@/i18n'
import { mockApi, renderPage } from '@/test/render'
import { Settings } from './Settings'

beforeAll(() => i18n.changeLanguage('en'))

const page = () => renderPage(<Settings />, { path: '/settings', url: '/settings' })

test('renders the saved values', async () => {
  mockApi()
  page()
  expect(await screen.findByRole('combobox', { name: 'When a run succeeds' })).toHaveTextContent('script.backup_ok')
  expect(screen.getByRole('combobox', { name: 'When a run finishes with a warning' })).toHaveTextContent('script.backup_warn')
  expect(screen.getByRole('combobox', { name: 'When a run fails' })).toHaveTextContent('script.backup_failed')
  expect(screen.getByRole('combobox', { name: 'Log level' })).toHaveTextContent(/\S/)
  expect(screen.getByLabelText(/After/)).toHaveValue(7)
  expect(screen.getByLabelText('Runs per item')).toHaveValue(30)
  expect(screen.getByLabelText('Days')).toHaveValue(90)
  expect(screen.getByRole('tab', { name: 'Automatic' })).toHaveAttribute('aria-selected', 'true')
  expect(screen.getByText('Europe/Brussels')).toBeInTheDocument()
  expect(await screen.findByText('Valid · 5 items · 3 targets')).toBeInTheDocument()
  expect(await screen.findByText('Generic rsync')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Save settings' })).toBeDisabled()
})

test('a user type waits for approval: the code is shown first and approval sends its fingerprint', async () => {
  const fp = 'a'.repeat(64)
  const calls = mockApi({
    types: [{ id: 'mine', name: 'Mine', version: '1', description: 'x', builtin: false, state: 'needs_approval', fingerprint: fp,
      approved: false, error: { code: 'type_not_approved', params: { type: 'mine' } } }],
    'types/mine/source': { fingerprint: fp, files: { 'type.json': '{"id":"mine"}', 'plan.py': 'def steps(ctx): return []' } },
  })
  page()
  expect(await screen.findByText(/Needs your approval/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Show code' }))
  expect(await screen.findByLabelText('plan.py')).toHaveTextContent('def steps(ctx): return []')
  expect(screen.getByRole('button', { name: /Hold to approve/ })).toBeInTheDocument()
  expect(calls.filter((c) => c.call.includes('approve'))).toEqual([])
})

test('saves a changed value', async () => {
  const calls = mockApi()
  page()
  const runs = await screen.findByLabelText('Runs per item')
  await userEvent.clear(runs)
  await userEvent.type(runs, '50')
  await userEvent.click(screen.getByRole('combobox', { name: 'When a run fails' }))
  await userEvent.click(await screen.findByRole('option', { name: 'None' }))
  await userEvent.click(screen.getByRole('tab', { name: 'Nederlands' }))
  await userEvent.click(screen.getByRole('button', { name: 'Save settings' }))
  const put = calls.find((c) => c.call === 'PUT settings')
  expect(put?.body).toMatchObject({
    keep_runs: 50, keep_days: 90, hook_success: 'script.backup_ok', hook_failure: null, language: 'nl',
  })
})

test('cancel resets the form', async () => {
  mockApi()
  page()
  const runs = await screen.findByLabelText('Runs per item')
  await userEvent.clear(runs)
  await userEvent.type(runs, '50')
  await userEvent.click(screen.getByRole('tab', { name: 'Nederlands' }))
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(runs).toHaveValue(30)
  expect(screen.getByRole('tab', { name: 'Automatic' })).toHaveAttribute('aria-selected', 'true')
  expect(screen.getByRole('button', { name: 'Save settings' })).toBeDisabled()
})

test('refreshes types and checks the config file', async () => {
  const calls = mockApi({ 'POST types/refresh': [], 'POST config/check': {} })
  page()
  await userEvent.click(await screen.findByRole('button', { name: 'Refresh' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Check again' }))
  expect(calls.map((c) => c.call)).toEqual(expect.arrayContaining(['POST types/refresh', 'POST config/check']))
})

test('the save result and a save error are announced in a live region', async () => {
  const overrides: Record<string, unknown> = { 'PUT settings': null }
  mockApi(overrides)
  page()
  const runs = await screen.findByLabelText('Runs per item')
  const status = screen.getByRole('status')
  expect(status).toHaveTextContent('Changes apply to the next run.')
  await userEvent.type(runs, '1')
  await userEvent.click(screen.getByRole('button', { name: 'Save settings' }))
  expect(await screen.findByRole('status')).toHaveTextContent('HTTP 404')

  delete overrides['PUT settings']
  await userEvent.click(screen.getByRole('button', { name: 'Save settings' }))
  expect(await screen.findByText('Settings saved.')).toBe(screen.getByRole('status'))
})

test.each([
  ['en', 'No backup types are loaded', 'Refresh'],
  ['nl', 'Er zijn geen back-uptypes geladen', 'Vernieuwen'],
])('with no backup types the list says how to get them (%s)', async (lng, title, refresh) => {
  await i18n.changeLanguage(lng)
  mockApi({ types: [] })
  page()
  expect(await screen.findByRole('heading', { name: title })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: refresh })).toBeInTheDocument()
  await i18n.changeLanguage('en')
})

test('a config file from a newer version is explained in the user\'s language, not as a raw error', async () => {
  mockApi({ config: { path: '/config/homebackup.yaml', valid: false, items: 0, targets: 0, error: 'config version 9 is newer',
    message: { code: 'config_newer', params: { found: 9, supported: 1 } } } })
  page()
  expect(await screen.findByText(/written by a newer HomeBackup \(config version 9; this version reads up to 1\)/)).toBeInTheDocument()
  expect(screen.queryByText('config version 9 is newer')).not.toBeInTheDocument()
})

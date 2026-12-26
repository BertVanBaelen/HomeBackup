import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '@/i18n'
import { api, mockApi, renderPage } from '@/test/render'
import { Targets } from './Targets'

beforeAll(() => i18n.changeLanguage('en'))

test('lists targets with status and the items that use them', async () => {
  mockApi()
  renderPage(<Targets />, { path: '/targets', url: '/targets' })
  const list = await screen.findByRole('list', { name: 'Targets' })
  const cards = within(list).getAllByRole('article')
  expect(cards).toHaveLength(3)
  expect(within(cards[0]).getByText('USB drive · exFAT')).toBeInTheDocument()
  expect(within(cards[0]).getByText('UUID 3E4F-91AB')).toBeInTheDocument()
  expect(within(cards[0]).getByText('Plugged in · /dev/sda2')).toBeInTheDocument()
  expect(within(cards[1]).getByText('Label HB-ARCHIVE')).toBeInTheDocument()
  expect(within(cards[1]).getByText('Not found. Plug the drive in.')).toBeInTheDocument()
  expect(within(cards[1]).getByText('ha-backups')).toBeInTheDocument()
  expect(within(cards[2]).getByText('Network share · SMB')).toBeInTheDocument()
  expect(within(cards[2]).getByText('//nas.local/backup')).toBeInTheDocument()
  expect(within(cards[2]).getByText(/^Reachable · .* free$/)).toBeInTheDocument()
  expect(within(cards[2]).getByRole('link', { name: 'Edit nas-backup' })).toHaveAttribute('href', '/targets/tg3')
  expect(screen.getByRole('link', { name: 'New target' })).toHaveAttribute('href', '/targets/new')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('with no targets the page invites creating one', async () => {
  mockApi({ targets: [] })
  renderPage(<Targets />, { path: '/targets', url: '/targets' })
  expect(await screen.findByRole('heading', { name: 'No targets yet' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'New target' })).toHaveAttribute('href', '/targets/new')
})

test('editing a used exFAT drive opens the sheet with its preset and blocks deleting', async () => {
  mockApi()
  renderPage(<Targets />, { path: '/targets/:id', url: '/targets/tg1' })
  const sheet = await screen.findByRole('dialog', { name: 'Edit target usb-stick' })
  expect(screen.getByText('Editing')).toBeInTheDocument()
  expect(within(sheet).getByRole('tab', { name: 'Drive or disk' })).toHaveAttribute('aria-selected', 'true')
  expect(within(sheet).getByText('exFAT preset')).toBeInTheDocument()
  expect(within(sheet).getByRole('textbox', { name: /rsync flags/ })).toHaveValue('-rt --no-perms --no-owner --no-group --modify-window=2')
  expect(within(sheet).getByText(/keeps times in 2-second steps/)).toBeInTheDocument()
  expect(within(sheet).getByRole('button', { name: /Delete target/ })).toBeDisabled()
  expect(within(sheet).getByText('Used by 2 items. Remove them first.')).toBeInTheDocument()

  // switching the filesystem swaps in that filesystem's preset
  await userEvent.click(within(sheet).getByRole('combobox', { name: 'Filesystem' }))
  await userEvent.click(await screen.findByRole('option', { name: 'ext4' }))
  expect(within(sheet).getByRole('textbox', { name: /rsync flags/ })).toHaveValue('-a')
})

test('Test target posts the current form and shows the result', async () => {
  const calls = mockApi()
  renderPage(<Targets />, { path: '/targets/:id', url: '/targets/tg1' })
  await userEvent.click(await screen.findByRole('button', { name: 'Test target' }))
  expect(await screen.findByText(/^Drive found as \/dev\/sda2 · mounts read\/write · .* free$/)).toBeInTheDocument()
  const post = calls.find((c) => c.call === 'POST targets/test')
  expect(post?.body).toMatchObject({ id: 'tg1', kind: 'drive', ident: '3E4F-91AB', min_free_bytes: 10737418240 })
})

test('a new SMB target saves with its password and the SMB preset', async () => {
  const calls = mockApi()
  renderPage(<Targets />, { path: '/targets/:id', url: '/targets/new' })
  const sheet = await screen.findByRole('dialog', { name: 'New target' })
  expect(within(sheet).queryByRole('button', { name: /Delete target/ })).not.toBeInTheDocument()
  await userEvent.type(within(sheet).getByRole('textbox', { name: 'Name' }), 'nas2')
  await userEvent.click(within(sheet).getByRole('tab', { name: 'Network share' }))
  expect(within(sheet).getByRole('tab', { name: 'Network share' })).toHaveAttribute('aria-selected', 'true')
  expect(within(sheet).getByRole('tab', { name: 'SMB' })).toHaveAttribute('aria-selected', 'true')
  await userEvent.type(within(sheet).getByRole('textbox', { name: 'Host' }), 'nas.local')
  await userEvent.type(within(sheet).getByRole('textbox', { name: 'Share' }), 'media')
  await userEvent.type(within(sheet).getByRole('textbox', { name: 'Username' }), 'hb')
  await userEvent.type(within(sheet).getByLabelText('Password'), 's3cret')
  await userEvent.click(within(sheet).getByRole('button', { name: 'Save' }))
  expect(await screen.findByText('navigated away')).toBeInTheDocument()
  const post = calls.find((c) => c.call === 'POST targets')
  expect(post?.body).toMatchObject({
    id: '', name: 'nas2', kind: 'share', protocol: 'smb', host: 'nas.local', share: 'media', username: 'hb',
    password: 's3cret', rsync_flags: '-rt --no-perms --no-owner --no-group', filesystem: null, ident: null,
  })
})

test('Cancel closes the sheet and goes back to the list', async () => {
  mockApi()
  renderPage(<Targets />, { path: '/targets/:id?', url: '/targets/tg1' })
  const sheet = await screen.findByRole('dialog', { name: 'Edit target usb-stick' })
  await userEvent.click(within(sheet).getByRole('button', { name: 'Cancel' }))
  // jsdom never fires the slide-out's animationend, so the closed sheet stays mounted
  await waitFor(() => expect(sheet).toHaveAttribute('data-state', 'closed'))
  expect(screen.queryByText('Editing')).not.toBeInTheDocument()
  // (the page is still aria-hidden behind that mounted sheet)
  expect(screen.getByRole('link', { name: 'Edit usb-stick', hidden: true })).toHaveAttribute('href', '/targets/tg1')
})

test('the sheet keeps Tab inside and gives focus back to its trigger on Escape', async () => {
  mockApi()
  renderPage(<Targets />, { path: '/targets/:id?', url: '/targets' })
  const edit = await screen.findByRole('link', { name: 'Edit usb-stick' })
  await userEvent.click(edit)
  const sheet = await screen.findByRole('dialog', { name: 'Edit target usb-stick' })
  await waitFor(() => expect(sheet).toContainElement(document.activeElement as HTMLElement))

  const save = within(sheet).getByRole('button', { name: 'Save' })
  save.focus()
  await userEvent.tab()
  expect(sheet).toContainElement(document.activeElement as HTMLElement)

  await userEvent.keyboard('{Escape}')
  await waitFor(() => expect(sheet).toHaveAttribute('data-state', 'closed'))
  // jsdom never ends the slide-out by itself
  sheet.dispatchEvent(Object.assign(new Event('animationend'), { animationName: getComputedStyle(sheet).animationName }))
  await waitFor(() => expect(sheet).not.toBeInTheDocument())
  expect(screen.getByRole('link', { name: 'Edit usb-stick' })).toHaveFocus()
})

test('a used target offers Restore, an unused one does not', async () => {
  const targets = api.targets as { used_by: string[] }[]
  mockApi({ targets: [targets[0], { ...targets[1], used_by: [] }], 'targets/tg1/restore': [] })
  renderPage(<Targets />, { path: '/targets', url: '/targets' })
  const [used, unused] = within(await screen.findByRole('list', { name: 'Targets' })).getAllByRole('article')
  expect(within(unused).queryByRole('button', { name: /Restore/ })).not.toBeInTheDocument()
  await userEvent.click(within(used).getByRole('button', { name: 'Restore from usb-stick' }))
  expect(await screen.findByRole('dialog', { name: 'Restore from usb-stick' })).toBeInTheDocument()
})

describe('cloud targets', () => {
  const account = '0123456789abcdef'.repeat(2)
  const none = {
    filesystem: null, find_by: null, ident: null, protocol: null, host: null, share: null, username: null,
    provider: null, account_id: null, jurisdiction: null, bucket: null, host_key: null, folder: null, budget_hours: null,
  }
  const rest = { mount_options: '', rsync_flags: '', min_free_bytes: 0 }
  const view = { ...none, ...rest, kind: 'cloud', password_set: true, used_by: [], status: { ok: true, problem: null, device: null, free_bytes: null } }
  const r2 = { ...view, id: 'tg8', name: 'r2', provider: 'cloudflare', account_id: account, jurisdiction: 'default', bucket: 'my-backups', username: 'AKID' }
  const box = {
    ...view, id: 'tg9', name: 'box', provider: 'hetzner_storagebox', host: 'u123456.your-storagebox.de', username: 'u123456',
    host_key: 'ssh-ed25519 AAAAC3', folder: 'homebackup', budget_hours: 12,
  }
  const sheetAt = async (url: string, name: string) => {
    renderPage(<Targets />, { path: '/targets/:id?', url })
    return within(await screen.findByRole('dialog', { name }))
  }
  type Sheet = Awaited<ReturnType<typeof sheetAt>>
  const tab = (s: Sheet, name: string) => userEvent.click(s.getByRole('tab', { name }))
  const type = (s: Sheet, label: string, text: string) => userEvent.type(s.getByLabelText(label), text)

  test('a new R2 target shows its fields and the derived endpoint, and posts only R2 fields', async () => {
    const calls = mockApi()
    const s = await sheetAt('/targets/new', 'New target')
    await type(s, 'Name', 'r2')
    await tab(s, 'Cloud')
    expect(s.getByRole('tab', { name: 'Cloudflare R2' })).toHaveAttribute('aria-selected', 'true')
    for (const gone of [/Extra mount options/, /rsync flags/, /Minimum free space/, /^Host$/, /Base folder/]) {
      expect(s.queryByLabelText(gone)).not.toBeInTheDocument()
    }
    expect(s.getByRole('spinbutton', { name: 'Time budget (hours)' })).toHaveValue(6)
    expect(s.getByLabelText('Secret access key')).toHaveAccessibleDescription(/cannot be read back/)
    await type(s, 'Account ID', account)
    await userEvent.click(s.getByRole('combobox', { name: 'Jurisdiction' }))
    await userEvent.click(await screen.findByRole('option', { name: 'European Union (EU)' }))
    expect(s.getByText(`https://${account}.eu.r2.cloudflarestorage.com`)).toBeInTheDocument()
    await type(s, 'Bucket', 'my-backups')
    await type(s, 'Access key ID', 'AKIDEXAMPLE')
    await type(s, 'Secret access key', 'demo-secret-value-0000')
    const secret = s.getByLabelText('Secret access key')
    await userEvent.click(s.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(calls.map((c) => c.call)).toEqual(['POST targets']))
    expect(calls[0].body).toEqual({
      ...none, ...rest, id: '', name: 'r2', kind: 'cloud', provider: 'cloudflare', account_id: account, jurisdiction: 'eu',
      bucket: 'my-backups', username: 'AKIDEXAMPLE', password: 'demo-secret-value-0000', budget_hours: 6,
    })
    // the secret does not stay in the form that is sliding shut
    await waitFor(() => expect(secret).toHaveValue(''))
  })

  test('switching kind or provider sends no stale fields and forgets what was typed for the other one', async () => {
    const calls = mockApi({ 'POST targets/test': { ok: true } })
    const s = await sheetAt('/targets/new', 'New target')
    await type(s, 'Name', 'x')
    await tab(s, 'Network share')
    await type(s, 'Host', 'nas.local')
    await type(s, 'Share', 'media')
    await type(s, 'Username', 'hb')
    await type(s, 'Password', 'demo-share-password')
    await userEvent.type(s.getByLabelText('Extra mount options'), 'vers=3.0')

    await tab(s, 'Cloud')
    expect(s.getByLabelText('Access key ID')).toHaveValue('')
    expect(s.getByLabelText('Secret access key')).toHaveValue('')
    await type(s, 'Account ID', account)
    await type(s, 'Access key ID', 'AKID')
    await type(s, 'Secret access key', 'demo-r2-secret-000000')

    await tab(s, 'Hetzner Storage Box')
    for (const label of ['Host', 'User', 'Password']) expect(s.getByLabelText(label)).toHaveValue('')
    await type(s, 'Host', 'u123456.your-storagebox.de')
    await type(s, 'User', 'u123456')
    await type(s, 'Password', 'demo-box-password')
    await type(s, 'Host key', 'ssh-ed25519 AAAAC3')
    await type(s, 'Base folder', 'homebackup')
    await userEvent.click(s.getByRole('button', { name: 'Test target' }))
    expect(await s.findByText('Listed, wrote and deleted a test file')).toBeInTheDocument()
    expect(s.queryByText(/free$/)).not.toBeInTheDocument()
    expect(calls.at(-1)?.body).toEqual({
      ...none, ...rest, id: '', name: 'x', kind: 'cloud', provider: 'hetzner_storagebox', host: 'u123456.your-storagebox.de',
      username: 'u123456', password: 'demo-box-password', host_key: 'ssh-ed25519 AAAAC3', folder: 'homebackup', budget_hours: 6,
    })

    // a result of the cloud test says nothing about a drive, and a drive gets none of the cloud fields
    await tab(s, 'Drive or disk')
    expect(s.queryByText('Listed, wrote and deleted a test file')).not.toBeInTheDocument()
    await userEvent.click(s.getByRole('button', { name: 'Test target' }))
    await waitFor(() => expect(calls).toHaveLength(2))
    expect(calls[1].body).toMatchObject({
      kind: 'drive', provider: null, account_id: null, jurisdiction: null, bucket: null, host_key: null, folder: null,
      budget_hours: null, host: null, username: null,
    })
    expect(calls[1].body).not.toHaveProperty('password')
  })

  test('looking at Cloud and back keeps the rsync flags of the drive; a share gets its own', async () => {
    mockApi({ targets: [{ ...(api.targets as object[])[0], filesystem: 'exfat', rsync_flags: '-rt --bwlimit=1000' }] })
    const s = await sheetAt('/targets/tg1', 'Edit target usb-stick')
    await tab(s, 'Cloud')
    await tab(s, 'Drive or disk')
    expect(s.getByLabelText(/rsync flags/)).toHaveValue('-rt --bwlimit=1000')
    await tab(s, 'Cloud')
    await tab(s, 'Network share')
    expect(s.getByLabelText(/rsync flags/)).toHaveValue('-rt --no-perms --no-owner --no-group')
  })

  test('a saved secret is only offered to be kept for the provider it belongs to', async () => {
    mockApi({ targets: [box] })
    const s = await sheetAt('/targets/tg9', 'Edit target box')
    const kept = 'Password is set — leave empty to keep it'
    expect(s.getByLabelText('Password')).toHaveAttribute('placeholder', kept)
    expect(s.getByLabelText('Password')).toHaveValue('')
    expect(s.getByRole('spinbutton', { name: 'Time budget (hours)' })).toHaveValue(12)
    await tab(s, 'Cloudflare R2')
    expect(s.getByLabelText('Secret access key')).not.toHaveAttribute('placeholder') // saving as R2 forgets the box's password
    await tab(s, 'Hetzner Storage Box')
    expect(s.getByLabelText('Host')).toHaveValue('u123456.your-storagebox.de')
    expect(s.getByLabelText('User')).toHaveValue('u123456')
    expect(s.getByLabelText('Password')).toHaveAttribute('placeholder', kept)
  })

  test('cards show the provider and where it points, without a free-space figure', async () => {
    mockApi({ targets: [r2, box] })
    renderPage(<Targets />, { path: '/targets', url: '/targets' })
    const [a, b] = within(await screen.findByRole('list', { name: 'Targets' })).getAllByRole('article')
    expect(within(a).getByText('Cloudflare R2')).toBeInTheDocument()
    expect(within(a).getByText('my-backups')).toBeInTheDocument()
    expect(within(b).getByText('Hetzner Storage Box')).toBeInTheDocument()
    expect(within(b).getByText('u123456.your-storagebox.de/homebackup')).toBeInTheDocument()
    for (const card of [a, b]) {
      expect(within(card).getByText('OK')).toBeInTheDocument()
      expect(within(card).queryByText(/free|Reachable/)).not.toBeInTheDocument()
    }
  })

  test('a refused save shows the translated reason, tied to its field', async () => {
    mockApi({ targets: [r2], 'PUT targets/tg8': new Response(JSON.stringify({ detail: { code: 'cloud_bucket', params: {} } }), { status: 422 }) })
    const s = await sheetAt('/targets/tg8', 'Edit target r2')
    await userEvent.click(s.getByRole('button', { name: 'Save' }))
    expect(await s.findByRole('alert')).toHaveTextContent('A bucket name is 3 to 63 lowercase letters')
    expect(s.getByLabelText('Bucket')).toHaveAttribute('aria-invalid', 'true')
    expect(s.getByLabelText('Bucket')).toHaveAccessibleDescription(/A bucket name is 3 to 63/)
    expect(s.getByLabelText('Account ID')).not.toHaveAttribute('aria-invalid')
  })
})

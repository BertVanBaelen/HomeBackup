import { render, screen, waitFor } from '@testing-library/react'
import App from '@/App'
import i18n from '@/i18n'
import { api, mockApi } from '@/test/render'

// App keeps one query cache for the whole module, so the Automatic tests run after an English one.
const settings = api.settings as object
afterEach(async () => {
  vi.restoreAllMocks()
  await i18n.changeLanguage('en')
})

test('Dutch in Settings makes the page Dutch, whatever the browser says', async () => {
  mockApi({ settings: { ...settings, language: 'nl' } })
  render(<App />)
  await waitFor(() => expect(document.documentElement.lang).toBe('nl'))
  expect(await screen.findByRole('tab', { name: 'Overzicht' })).toBeInTheDocument()
})

test('Automatic with an English Home Assistant stays English', async () => {
  vi.spyOn(navigator, 'language', 'get').mockReturnValue('en-US')
  mockApi({ settings: { ...settings, language: 'auto' } })
  render(<App />)
  await waitFor(() => expect(document.documentElement.lang).toBe('en'))
  expect(await screen.findByRole('tab', { name: 'Dashboard' })).toBeInTheDocument()
})

test('Automatic follows the language of Home Assistant (here the browser, outside HA)', async () => {
  vi.spyOn(navigator, 'language', 'get').mockReturnValue('nl-BE')
  mockApi({ settings: { ...settings, language: 'auto' } })
  render(<App />)
  await waitFor(() => expect(document.documentElement.lang).toBe('nl'))
})

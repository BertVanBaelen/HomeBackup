import { act, fireEvent, render, screen } from '@testing-library/react'
import { Trash2 } from 'lucide-react'
import i18n from '@/i18n'
import { HoldConfirm } from './HoldConfirm'

beforeAll(() => i18n.changeLanguage('en'))

// Real timers with a short hold: motion's frame loop does not survive fake timers from one test to the next.
const hold = (ms: number) => act(() => new Promise((r) => setTimeout(r, ms)))

test.each(['Enter', ' '])('holding %j for the full time confirms; releasing early cancels', async (key) => {
  const onConfirm = vi.fn()
  render(<HoldConfirm label="Delete" icon={Trash2} holdDuration={200} onConfirm={onConfirm} />)
  const button = screen.getByRole('button', { name: 'Delete' })

  fireEvent.keyDown(button, { key })
  await hold(60)
  fireEvent.keyUp(button, { key })
  await hold(300)
  expect(onConfirm).not.toHaveBeenCalled()

  fireEvent.keyDown(button, { key })
  fireEvent.keyDown(button, { key, repeat: true })
  await hold(350)
  fireEvent.keyUp(button, { key })
  expect(onConfirm).toHaveBeenCalledTimes(1)
})

test.each(['disabled', 'aria-disabled'])('a hold ends when the button turns %s, and does not go on later', async (off) => {
  const onConfirm = vi.fn()
  const button = (props = {}) => <HoldConfirm label="Delete" icon={Trash2} holdDuration={200} onConfirm={onConfirm} {...props} />
  const { rerender } = render(button())
  fireEvent.pointerDown(screen.getByRole('button', { name: 'Delete' }), { button: 0 })
  await hold(60)
  rerender(button({ [off]: true }))
  await hold(300)
  rerender(button())
  await hold(300)
  expect(onConfirm).not.toHaveBeenCalled()
})

test('a pointer released early cancels; a full hold confirms', async () => {
  const onConfirm = vi.fn()
  render(<HoldConfirm label="Delete" icon={Trash2} holdDuration={200} onConfirm={onConfirm} />)
  const button = screen.getByRole('button', { name: 'Delete' })

  fireEvent.pointerDown(button, { button: 0 })
  await hold(60)
  fireEvent.pointerUp(button)
  await hold(300)
  expect(onConfirm).not.toHaveBeenCalled()

  fireEvent.pointerDown(button, { button: 0 })
  await hold(350)
  expect(onConfirm).toHaveBeenCalledTimes(1)
})

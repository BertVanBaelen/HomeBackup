import { describe, expect, it } from 'vitest'
import { ApiError } from './client'

describe('ApiError', () => {
  it('shows a language-neutral 409 detail translated, with its parameters', () => {
    const e = new ApiError(409, { code: 'target_busy', params: { target: 'Backup disk' } })
    expect(e.message).toContain('Backup disk')
    expect(e.message).not.toBe('target_busy')
  })
  it('keeps a string detail and falls back to the status', () => {
    expect(new ApiError(409, 'Config file is invalid').message).toBe('Config file is invalid')
    expect(new ApiError(500, null).message).toBe('HTTP 500')
  })
})

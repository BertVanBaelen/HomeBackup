import en1 from './en/common.json'
import nl1 from './nl/common.json'
import en2 from './en/editor.json'
import nl2 from './nl/editor.json'

const keys = (o: object, p = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (typeof v === 'object' && v ? keys(v, p + k + '.') : [p + k]))

test('the user-type and overlap messages exist in en and nl', () => {
  const mine = (k: string) => /^msg\.(type_|overlap_|source_outside|program_not_allowed_for|argv_|target_flags|rsync_(operands|target|source))/.test(k)
  expect(keys(nl1).filter(mine).sort()).toEqual(keys(en1).filter(mine).sort())
  expect(keys(en1).filter(mine).length).toBeGreaterThan(20)
})

test('the Immich messages exist in en and nl', () => {
  const mine = (k: string) => /immich|list_|find_|capture_/.test(k)
  expect(keys(nl1).filter(mine).sort()).toEqual(keys(en1).filter(mine).sort())
  expect(keys(nl2).filter(mine).sort()).toEqual(keys(en2).filter(mine).sort())
})

test('every string exists in English and Dutch (plural forms aside)', () => {
  const files = import.meta.glob<Record<string, unknown>>('./*/*.json', { eager: true, import: 'default' })
  const base = (o: object) => [...new Set(keys(o).map((k) => k.replace(/_(zero|one|two|few|many|other)$/, '')))].sort()
  for (const [path, en] of Object.entries(files).filter(([p]) => p.startsWith('./en/'))) {
    expect(base(files[path.replace('./en/', './nl/')]), path).toEqual(base(en))
  }
})

test('every archive message and plan step text exists in en and nl', () => {
  const codes = [
    'compress_type', 'compress_delete', 'compress_item_id', 'compress_vfat', 'compress_media', 'archive_tools_missing', 'tar_shape',
    'archive_folder_unsafe', 'archive_partial_exists', 'archive_inexact', 'archive_failed', 'archive_no_space', 'archive_too_large',
    'archive_verify_failed', 'archive_replace_failed', 'archive_not_synced', 'archive_write_failed',
    ...['sweep', 'archive', 'verify', 'replace', 'fstype'].flatMap((r) => [`step_${r}`, `why_${r}`]),
  ].map((c) => `msg.${c}`)
  for (const k of codes) {
    expect(keys(en1), k).toContain(k)
    expect(keys(nl1), k).toContain(k)
  }
})

test('every restore message, note and step text exists in en and nl', () => {
  const codes = [
    ...['by_hand', 'never_backed_up', 'item_changed', 'overlap', 'folder_missing', 'archive_missing', 'archive_unsafe',
      'extract_failed', 'link_in_way', 'no_space', 'unreadable', 'write_failed', 'stale', 'needs_dry_run', 'waiting',
      'items_failed', 'items_warning', 'shape', 'unfinished', 'note_ha', 'note_immich', 'note_recent', 'note_owners',
      'note_creates', 'note_delete'].map((c) => `restore_${c}`),
    'why_mount_ro',
    ...['compare', 'list', 'extract', 'restore_copy'].flatMap((r) => [`step_${r}`, `why_${r}`]),
  ].map((c) => `msg.${c}`)
  for (const k of codes) {
    expect(keys(en1), k).toContain(k)
    expect(keys(nl1), k).toContain(k)
  }
})

test('every cloud, data-leaving and cloud-restore code the backend sends exists in en and nl', () => {
  const codes = [
    ...['provider', 'account', 'bucket', 'key_id', 'host', 'user', 'host_key', 'folder', 'secret', 'type', 'delete', 'compress', 'path',
      'source_file', 'secret_failed', 'secret_missing', 'source_missing', 'host_key_refused', 'clock', 'credentials', 'place_missing',
      'budget'].map((c) => `cloud_${c}`),
    'rclone_shape', 'rclone_failed', 'rclone_partial', 'step_cloud_copy', 'why_cloud_copy',
    ...['changed', 'plaintext', 'plaintext_nfs', 'homeassistant', 'homeassistant_cloud', 'backup', 'private'].map((c) => `leaving_${c}`),
    'step_fetch', 'why_fetch', 'step_fetch_check', 'why_fetch_check', 'restore_fetch_failed', 'restore_file_and_folder',
  ].map((c) => `msg.${c}`)
  for (const k of codes) {
    expect(keys(en1), k).toContain(k)
    expect(keys(nl1), k).toContain(k)
  }
})

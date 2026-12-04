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

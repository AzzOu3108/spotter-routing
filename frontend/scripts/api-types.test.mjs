// @vitest-environment node
import { readFile } from 'node:fs/promises'
import { expect, test } from 'vitest'
import { OUTPUT_PATH, generateApiTypes } from './api-types.mjs'

test('the committed API types match the backend schema', async () => {
  const committed = await readFile(OUTPUT_PATH, 'utf8')
  // Run `npm run gen:types` after changing the schema.
  expect(committed.replaceAll('\r\n', '\n')).toBe((await generateApiTypes()).replaceAll('\r\n', '\n'))
})

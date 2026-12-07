// Generates the TypeScript types of the analysis response from the backend's JSON
// Schema, the single source of truth for the API contract (backend/README.md).
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { compile } from 'json-schema-to-typescript'

const here = dirname(fileURLToPath(import.meta.url))

export const SCHEMA_PATH = resolve(
  here,
  '../../backend/trips/api/schema/analyze_response.schema.json',
)
export const OUTPUT_PATH = resolve(here, '../src/types/analyze-response.generated.ts')

const BANNER = `/* Generated from backend/trips/api/schema/analyze_response.schema.json.
 * Do not edit: change the schema, then run \`npm run gen:types\`. */`

// Arrays longer than this keep their length limits in the schema (the API tests check
// them) but become plain arrays in TypeScript, not 49-element tuples.
const MAX_TUPLE_LENGTH = 3

/** The generated TypeScript source for the current schema. */
export async function generateApiTypes() {
  const schema = JSON.parse(await readFile(SCHEMA_PATH, 'utf8'))
  return compile(withoutLongTuples(withDraft07Tuples(schema)), 'AnalyzeTripResponse', {
    bannerComment: BANNER,
    additionalProperties: false,
    strictIndexSignatures: true,
    unreachableDefinitions: true,
  })
}

// The schema is draft 2020-12, where a tuple is `prefixItems`; the generator only reads the
// older form (`items` as an array) and would type each element as unknown.
function withDraft07Tuples(node) {
  if (Array.isArray(node)) return node.map(withDraft07Tuples)
  if (node === null || typeof node !== 'object') return node
  const copy = Object.fromEntries(
    Object.entries(node).map(([key, value]) => [key, withDraft07Tuples(value)]),
  )
  if (Array.isArray(copy.prefixItems)) {
    copy.items = copy.prefixItems
    delete copy.prefixItems
  }
  return copy
}

function withoutLongTuples(node) {
  if (Array.isArray(node)) return node.map(withoutLongTuples)
  if (node === null || typeof node !== 'object') return node
  const copy = Object.fromEntries(
    Object.entries(node).map(([key, value]) => [key, withoutLongTuples(value)]),
  )
  if ((copy.minItems ?? 0) > MAX_TUPLE_LENGTH || (copy.maxItems ?? 0) > MAX_TUPLE_LENGTH) {
    delete copy.minItems
    delete copy.maxItems
  }
  return copy
}

import { writeFile } from 'node:fs/promises'
import { OUTPUT_PATH, generateApiTypes } from './api-types.mjs'

await writeFile(OUTPUT_PATH, await generateApiTypes(), 'utf8')
console.log(`Wrote ${OUTPUT_PATH}`)

// Regenerates src/theme.generated.css from the THEMES catalog. Requires Node >= 22.18 (native TypeScript stripping).
import { writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { DEFAULT_THEME_ID, THEME_LIST } from '../src/themes.ts'
import { renderThemeCss } from '../src/themeCss.ts'

const target = fileURLToPath(new URL('../src/theme.generated.css', import.meta.url))
writeFileSync(target, renderThemeCss(THEME_LIST, DEFAULT_THEME_ID))
console.log(`Wrote ${target}`)

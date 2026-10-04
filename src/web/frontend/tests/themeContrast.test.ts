import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { DEFAULT_THEME_ID, THEME_LIST } from '../src/themes'
import { hexToOklch, renderThemeCss } from '../src/themeCss'

type Rgb = [number, number, number]

const read = (file: string) => readFileSync(resolve(process.cwd(), file), 'utf8')

function hexToRgb(hex: string): Rgb {
  const n = parseInt(hex.slice(1), 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}

function channel(c: number): number {
  const s = c / 255
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
}

function luminance([r, g, b]: Rgb): number {
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(hexToRgb(a)), luminance(hexToRgb(b))].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

function oklchToRgb(L: number, C: number, H: number): Rgb {
  const a = C * Math.cos((H * Math.PI) / 180)
  const b = C * Math.sin((H * Math.PI) / 180)
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3
  const lin = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ]
  const enc = (x: number) => 255 * (x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055)
  return lin.map((x) => Math.round(Math.min(255, Math.max(0, enc(x))))) as Rgb
}

// Text-bearing tokens need WCAG AA body contrast (4.5:1); graphical tokens and control borders need 3:1.
const TEXT_TOKENS = ['text', 'textBright', 'dim', 'primary', 'accent', 'success', 'danger', 'warning', 'thinking'] as const
const GRAPHICAL_TOKENS = ['accentBright', 'ruleStrong'] as const
const GROUNDS = ['bg', 'surface'] as const

describe('theme palette accessibility', () => {
  describe.each(THEME_LIST.map((t) => [t.id, t] as const))('%s', (_id, theme) => {
    it.each(TEXT_TOKENS)('%s meets 4.5:1 on bg and surface', (token) => {
      for (const ground of GROUNDS) {
        expect(contrast(theme.colors[token], theme.colors[ground]), `${token} on ${ground}`).toBeGreaterThanOrEqual(4.5)
      }
    })

    it.each(GRAPHICAL_TOKENS)('%s meets 3:1 on bg and surface', (token) => {
      for (const ground of GROUNDS) {
        expect(contrast(theme.colors[token], theme.colors[ground]), `${token} on ${ground}`).toBeGreaterThanOrEqual(3)
      }
    })
  })
})

describe('generated theme CSS', () => {
  it('is up to date with themes.ts (run `npm run generate:themes`)', () => {
    expect(read('src/theme.generated.css')).toBe(renderThemeCss(THEME_LIST, DEFAULT_THEME_ID))
  })

  it('emits the default theme first so :root cannot override other [data-theme] blocks', () => {
    const css = renderThemeCss(THEME_LIST, DEFAULT_THEME_ID)
    expect(css.indexOf(`:root, [data-theme="${DEFAULT_THEME_ID}"]`)).toBeLessThan(css.indexOf('[data-theme="rubedo"]'))
  })

  it('round-trips every color through OKLCH within one 8-bit step', () => {
    for (const theme of THEME_LIST) {
      for (const [name, hex] of Object.entries(theme.colors)) {
        const [L, C, H] = hexToOklch(hex)
        const rgb = oklchToRgb(Number(L.toFixed(4)), Number(C.toFixed(4)), Number(H.toFixed(2)))
        hexToRgb(hex).forEach((expected, i) => {
          expect(Math.abs(rgb[i] - expected), `${theme.id}.${name}`).toBeLessThanOrEqual(1)
        })
      }
    }
  })

  it('only references primitives that every theme defines', () => {
    const defined = new Set(
      [...renderThemeCss(THEME_LIST, DEFAULT_THEME_ID).matchAll(/--c-([\w-]+):/g)].map((m) => m[1]),
    )
    const used = [...read('src/tokens.css').matchAll(/var\(--c-([\w-]+)\)/g)].map((m) => m[1])
    expect(used.length).toBeGreaterThan(0)
    for (const name of used) expect(defined.has(name), `--c-${name}`).toBe(true)
  })
})

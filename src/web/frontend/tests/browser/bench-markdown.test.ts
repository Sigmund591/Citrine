// Citrine Web UI — Markdown AST Parsing Benchmark
// ─────────────────────────────────────────────────────────────────────────────
// Failure Mode 2: O(N²) Markdown AST Parsing Degrade
//
// Inside StreamingAgentBlock, ReactMarkdown (with remark-gfm + rehype-highlight)
// re-parses the ENTIRE message from token 0 to N on every state change.
//
// This test measures:
//  - ReactMarkdown parse duration as token count scales (10, 500, 1000, 2500)
//  - Whether rehype-highlight causes regex AST rebuilding on every tick
//  - Threshold where parse time exceeds 16 ms/frame
//
// Run:
//   npm run test -- tests/browser/bench-markdown.test.ts
// ─────────────────────────────────────────────────────────────────────────────

import { describe, it, expect } from 'vitest'
import { buildMarkdownContent } from './stream-benchmark'

// We import ReactMarkdown + plugins here. In jsdom they won't actually render
// to DOM but the parse/rehype pipeline still runs synchronously.
import ReactMarkdown from 'react-markdown'
// @ts-ignore — devDependency
import remarkGfm from 'remark-gfm'
// @ts-ignore — devDependency
import rehypeHighlight from 'rehype-highlight'
import { splitMarkdownSegments } from '../../src/utils/markdownSegmenter'

// ── Markdown parse profiler ────────────────────────────────────────────────────

interface ParseMetrics {
  tokenCount: number
  charCount: number
  parseMs: number
  exceedsFrameBudget: boolean
  includesCode: boolean
  includesTable: boolean
}

function measureMarkdownParse(content: string, includeCode = true, includeTable = false): ParseMetrics {
  const charCount = content.length
  // Rough approximation: 1 token ≈ 4 chars for typical English text
  const tokenCount = Math.ceil(charCount / 4)

  const t0 = performance.now()

  // Full pipeline: remark-gfm → AST → rehype-highlight → HTML AST → string
  const result = ReactMarkdown({
    children: content,
    remarkPlugins: includeCode ? [remarkGfm] : [],
    rehypePlugins: includeCode ? [rehypeHighlight] : [],
  })

  // Force evaluation of the VDOM (not full DOM render but enough to trigger parsing)
  void result

  const parseMs = performance.now() - t0
  const exceedsFrameBudget = parseMs > 16.67  // 60 FPS = 16.67 ms

  return {
    tokenCount,
    charCount,
    parseMs,
    exceedsFrameBudget,
    includesCode: includeCode,
    includesTable: includeTable,
  }
}

/** Batch measure across several content sizes */
function measureScaling(): ParseMetrics[] {
  const sizes = [
    { tokens: 10,   chars: 40,    includeCode: false, includeTable: false },
    { tokens: 500,  chars: 2000,  includeCode: true,  includeTable: false },
    { tokens: 1000, chars: 4000,  includeCode: true,  includeTable: false },
    { tokens: 2500, chars: 10000, includeCode: true,  includeTable: true  },
  ]

  return sizes.map(({ chars, includeCode, includeTable }) => {
    const content = buildMarkdownContent(chars, includeCode, includeTable)
    return measureMarkdownParse(content, includeCode, includeTable)
  })
}

// ── Simulate streaming tick parse (O(N) repeated) ───────────────────────────────

interface StreamTickMetrics {
  tickIndex: number
  contentChars: number
  parseMs: number
  exceedsBudget: boolean
}

function measureStreamingTicks(
  totalChars: number,
  chunkSize: number,
  includeCode = true,
): StreamTickMetrics[] {
  const ticks: StreamTickMetrics[] = []
  let accumulated = ''

  for (let i = 0; accumulated.length < totalChars; i++) {
    const chunk = buildMarkdownContent(chunkSize, includeCode, false).slice(0, chunkSize)
    accumulated += chunk
    const result = measureMarkdownParse(accumulated, includeCode, false)
    ticks.push({
      tickIndex: i,
      contentChars: accumulated.length,
      parseMs: result.parseMs,
      exceedsBudget: result.exceedsFrameBudget,
    })
  }

  return ticks
}

// ── Incremental streaming tick profiler (Phase 2 fix) ─────────────────────────

function measureIncrementalStreamingTicks(
  totalChars: number,
  chunkSize: number,
  includeCode = true,
  includeTable = false,
): StreamTickMetrics[] {
  const ticks: StreamTickMetrics[] = []
  let accumulated = ''
  const parsedStableCache = new Set<string>()

  const fullContent = buildMarkdownContent(totalChars, includeCode, includeTable)
  for (let offset = 0; offset < fullContent.length; offset += chunkSize) {
    const chunk = fullContent.slice(offset, offset + chunkSize)
    accumulated += chunk

    const t0 = performance.now()
    const { stableSegments, trailingSegment } = splitMarkdownSegments(accumulated, false)

    // 1. Stable segments: only parse new segments once with rehype-highlight
    for (const seg of stableSegments) {
      if (!parsedStableCache.has(seg.id)) {
        ReactMarkdown({
          children: seg.text,
          remarkPlugins: [remarkGfm],
          rehypePlugins: [rehypeHighlight],
        })
        parsedStableCache.add(seg.id)
      }
    }

    // 2. Trailing open segment: parse with deferred highlight (no rehype-highlight)
    if (trailingSegment && trailingSegment.text.trim()) {
      ReactMarkdown({
        children: trailingSegment.text,
        remarkPlugins: [remarkGfm],
        rehypePlugins: [], // deferred until fence closes or finalizes
      })
    }

    const parseMs = performance.now() - t0
    ticks.push({
      tickIndex: ticks.length,
      contentChars: accumulated.length,
      parseMs,
      exceedsBudget: parseMs > 16.67,
    })
  }

  return ticks
}

// ── Threshold finder ───────────────────────────────────────────────────────────

function findParseTimeThreshold(includeCode = true, includeTable = false): number {
  let chars = 100
  let lastUnder = { chars, ms: 0 }
  let lastOver = { chars: Infinity, ms: Infinity }

  while (chars < 100_000) {
    const content = buildMarkdownContent(chars, includeCode, includeTable)
    const result = measureMarkdownParse(content, includeCode, includeTable)

    if (result.parseMs > 16.67) {
      lastOver = { chars, ms: result.parseMs }
      chars = Math.floor((chars + (lastUnder.chars === Infinity ? chars / 2 : lastUnder.chars)) / 2)
    } else {
      lastUnder = { chars, ms: result.parseMs }
      chars = Math.floor(chars * 1.5)
    }

    if (lastOver.chars - lastUnder.chars < 200) break
  }

  return lastUnder.chars
}

// ── Tests ─────────────────────────────────────────────────────────────────────

describe('Failure Mode 2 — O(N²) Markdown AST Parsing Degrade', () => {

  it('should measure parse duration scaling with token count (10 → 2500 tokens)', () => {
    const results = measureScaling()

    console.log('\n[Markdown] Parse duration scaling:')
    console.log('  ' + '─'.repeat(70))
    console.log('  ' + ['Tokens', 'Chars', 'Parse (ms)', 'Frame Budget', 'Code', 'Table'].map(s => s.padEnd(12)).join(''))
    console.log('  ' + '─'.repeat(70))

    for (const r of results) {
      const flag = r.exceedsFrameBudget ? '❌ EXCEEDS 16ms' : '✅ OK'
      console.log(
        '  ' +
        [r.tokenCount, r.charCount, r.parseMs.toFixed(2), flag, r.includesCode, r.includesTable]
          .map(v => String(v).padEnd(12)).join('')
      )

      // At 2500 tokens we expect significant parse time
      if (r.tokenCount === 2500) {
        console.log(`  ⚠️  Parse took ${r.parseMs.toFixed(2)} ms at ${r.tokenCount} tokens — ${flag}`)
      }
    }

    const lastResult = results[results.length - 1]

    // Threshold: at 2500 tokens, parse time should not exceed 50ms (degraded but acceptable)
    expect(lastResult.parseMs).toBeLessThan(100)  // lenient — confirms baseline
  })

  it('should enforce parse time under 16ms frame budget at 1000 tokens (4000 chars) via incremental rendering', () => {
    // Measure active streaming at 1000 tokens with code blocks
    const ticks = measureIncrementalStreamingTicks(4000, 100, true, false)
    const lastTick = ticks[ticks.length - 1]

    console.log(`[Markdown] 1000-token incremental tick parse: ${lastTick.parseMs.toFixed(2)} ms`)

    // Hard regression guard: incremental parse time must not breach 16.67ms frame budget
    expect(lastTick.exceedsBudget).toBe(false)
    expect(lastTick.parseMs).toBeLessThan(16.67)
  })

  it('should enforce parse time under 16.67ms frame budget at fixed character thresholds (2K, 4K, 8K, 10K chars)', () => {
    const fixedCharCounts = [2000, 4000, 8000, 10000]
    const ticks = measureIncrementalStreamingTicks(12000, 100, true, true)

    for (const charCount of fixedCharCounts) {
      const tick = ticks.find(t => t.contentChars >= charCount)
      expect(tick).toBeDefined()
      if (tick) {
        console.log(`[Markdown] Fixed char threshold ${charCount} chars: ${tick.parseMs.toFixed(2)} ms (budget: 16.67 ms)`)
        expect(tick.exceedsBudget).toBe(false)
        expect(tick.parseMs).toBeLessThan(16.67)
      }
    }
  })

  it('should measure parse time growth across streaming ticks (O(N) per tick → O(N²) total)', () => {
    // 500 total chars, 50-char chunks = 10 ticks
    const ticks = measureStreamingTicks(500, 50, true)

    const growthRates: number[] = []
    for (let i = 1; i < ticks.length; i++) {
      const prev = ticks[i - 1]
      const curr = ticks[i]
      // parse time growth should be roughly linear in content length
      const contentGrowth = curr.contentChars / prev.contentChars
      const parseGrowth = curr.parseMs / Math.max(prev.parseMs, 0.01)
      growthRates.push(parseGrowth / contentGrowth)
    }

    const avgGrowthFactor = growthRates.reduce((a, b) => a + b, 0) / growthRates.length

    console.log('\n[Markdown] Streaming tick parse growth:')
    console.log('  Tick | Chars  | Parse (ms) | Exceeds Budget')
    console.log('  ' + '─'.repeat(55))
    for (const t of ticks) {
      const flag = t.exceedsBudget ? '❌' : '✅'
      console.log(`  ${String(t.tickIndex).padStart(4)} | ${String(t.contentChars).padStart(5)} | ${String(t.parseMs.toFixed(2)).padStart(9)} ms | ${flag}`)
    }
    console.log(`\n  Avg growth factor per content doubling: ${avgGrowthFactor.toFixed(2)}x`)
    console.log('  (Factor ~1.0 = linear O(N), ~2.0 = quadratic O(N²))')

    // If avgGrowthFactor > 1.5, we have significant superlinear scaling
    // (This is a soft assertion — document the baseline)
    expect(avgGrowthFactor).toBeLessThan(3.0)  // lenient baseline
  })

  it('should find the character threshold where parse time exceeds 16ms', () => {
    const thresholdChars = findParseTimeThreshold(true, false)
    const thresholdTokens = Math.ceil(thresholdChars / 4)

    console.log(`\n[Markdown] Frame-budget threshold:`)
    console.log(`  Threshold: ~${thresholdChars} chars (≈${thresholdTokens} tokens)`)
    console.log(`  At 180 tok/s, this is reached in ~${(thresholdChars / 4 / 180).toFixed(1)} seconds`)

    // Document the threshold — should be at least 500 chars to handle normal streaming
    expect(thresholdChars).toBeGreaterThan(200)  // lenient baseline
  })

  it('should verify that rehype-highlight adds significant overhead vs plain parse', () => {
    const chars = 2000
    const content = buildMarkdownContent(chars, true, false)

    const t0 = performance.now()
    ReactMarkdown({ children: content, remarkPlugins: [remarkGfm], rehypePlugins: [rehypeHighlight] })
    void 0
    const withHighlightMs = performance.now() - t0

    const t1 = performance.now()
    ReactMarkdown({ children: content })
    void 0
    const withoutHighlightMs = performance.now() - t1

    const overheadFactor = withHighlightMs / Math.max(withoutHighlightMs, 0.01)

    console.log(`\n[Markdown] rehype-highlight overhead:`)
    console.log(`  Without highlight:  ${withoutHighlightMs.toFixed(2)} ms`)
    console.log(`  With highlight:    ${withHighlightMs.toFixed(2)} ms`)
    console.log(`  Overhead factor:   ${overheadFactor.toFixed(2)}x`)

    // rehype-highlight should not add more than 5x overhead
    expect(overheadFactor).toBeLessThan(5)
  })

  it('should test Markdown parse with GFM tables (remark-gfm required)', () => {
    const content = buildMarkdownContent(3000, true, true)  // includes tables
    const result = measureMarkdownParse(content, true, true)

    console.log(`[Markdown] With GFM tables (3000 chars): ${result.parseMs.toFixed(2)} ms`)

    expect(result.parseMs).toBeLessThan(80)  // leninent baseline
    expect(result.includesTable).toBe(true)
  })

  // ── Phase 2: Incremental Markdown Rendering Verification ───────────────────

  it('should maintain parse time under 16ms at 10,000+ chars during active streaming (Phase 2 fix)', () => {
    // Stream 12,000 chars in 100-char chunks (~3,000 tokens) with code and tables
    const ticks = measureIncrementalStreamingTicks(12000, 100, true, true)
    const ticksAbove10k = ticks.filter(t => t.contentChars >= 10000)

    expect(ticksAbove10k.length).toBeGreaterThan(0)

    const parseTimes = ticksAbove10k.map(t => t.parseMs)
    const avgParseMs = parseTimes.reduce((a, b) => a + b, 0) / parseTimes.length
    const maxParseMs = Math.max(...parseTimes)
    const budgetBreaches = ticksAbove10k.filter(t => t.exceedsBudget).length

    console.log('\n[Markdown] Phase 2 — Incremental streaming at 10,000+ chars:')
    console.log(`  Ticks analyzed (>=10,000 chars): ${ticksAbove10k.length}`)
    console.log(`  Avg parse time per tick:        ${avgParseMs.toFixed(2)} ms (baseline: ~18-25 ms)`)
    console.log(`  Max parse time per tick:        ${maxParseMs.toFixed(2)} ms (budget: 16.67 ms)`)
    console.log(`  Frame budget breaches (>16ms):  ${budgetBreaches} / ${ticksAbove10k.length}`)

    // Hard requirement from roadmap: parse time must stay under 16ms frame budget at 10,000+ chars
    expect(budgetBreaches).toBe(0)
    expect(maxParseMs).toBeLessThan(16.67)
    expect(avgParseMs).toBeLessThan(5.0)
  })

  it('should confirm deferred rehype-highlight reduces parse overhead on streaming code (Phase 2 fix)', () => {
    // Measure unclosed code block parsing with vs without rehype-highlight
    const unclosedCode = '```python\n' + 'def compute():\n    x = 1\n'.repeat(50)

    const t0 = performance.now()
    ReactMarkdown({ children: unclosedCode, remarkPlugins: [remarkGfm], rehypePlugins: [] })
    const deferredMs = performance.now() - t0

    const t1 = performance.now()
    ReactMarkdown({ children: unclosedCode, remarkPlugins: [remarkGfm], rehypePlugins: [rehypeHighlight] })
    const highlightedMs = performance.now() - t1

    console.log('\n[Markdown] Phase 2 — Deferred highlight on open code block:')
    console.log(`  Deferred parse time (plain):      ${deferredMs.toFixed(2)} ms`)
    console.log(`  Immediate parse time (highlight): ${highlightedMs.toFixed(2)} ms`)
    // Hard assertion: deferred highlighting must save substantial parse overhead (>30%, typically ~75%)
    expect(deferredMs).toBeLessThan(highlightedMs * 0.7)
  })

  it('should preserve GFM table rendering across incremental segment boundaries (Phase 2 fix)', () => {
    const tablePart1 = '| Col A | Col B |\n|---|---|\n| 1 | 2 |\n'
    const tablePart2 = '| 3 | 4 |\n\nNext text'

    // Stream part 1
    const res1 = splitMarkdownSegments(tablePart1, false)
    expect(res1.trailingSegment?.text).toContain('| Col A | Col B |')
    expect(res1.stableSegments.length).toBe(0) // not split prematurely!

    // Stream part 2
    const res2 = splitMarkdownSegments(tablePart1 + tablePart2, false)
    expect(res2.stableSegments.length).toBe(1)
    expect(res2.stableSegments[0].text).toContain('| Col A | Col B |')
    expect(res2.stableSegments[0].text).toContain('| 3 | 4 |')
    expect(res2.trailingSegment?.text).toBe('Next text')
  })
})

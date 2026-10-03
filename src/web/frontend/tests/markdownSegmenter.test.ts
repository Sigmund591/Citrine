// Citrine Web UI — Markdown Segmenter Unit Tests
// ─────────────────────────────────────────────────────────────────────────────
// Tests segmentation correctness for incremental markdown rendering (Phase 2).
// Verifies:
//  - Paragraph boundaries
//  - Code fence integrity (3+ backticks, tildes, inner blank lines)
//  - Deferred highlighting on open code blocks
//  - GFM Table integrity across segment boundaries
//  - Loose and tight list preservation
//  - Finalized vs streaming modes
// ─────────────────────────────────────────────────────────────────────────────

import { describe, it, expect } from 'vitest'
import { splitMarkdownSegments } from '../src/utils/markdownSegmenter'

describe('splitMarkdownSegments', () => {
  it('returns empty segments for empty or blank input', () => {
    expect(splitMarkdownSegments('').allSegments).toEqual([])
    expect(splitMarkdownSegments('   \n\n  ').allSegments).toEqual([])
  })

  it('handles a single streaming paragraph without trailing newline', () => {
    const res = splitMarkdownSegments('Hello world', false)
    expect(res.stableSegments.length).toBe(0)
    expect(res.trailingSegment).not.toBeNull()
    expect(res.trailingSegment?.text).toBe('Hello world')
    expect(res.trailingSegment?.isComplete).toBe(false)
  })

  it('finalizes a single paragraph when finalized is true', () => {
    const res = splitMarkdownSegments('Hello world', true)
    expect(res.stableSegments.length).toBe(1)
    expect(res.stableSegments[0].text).toBe('Hello world')
    expect(res.stableSegments[0].isComplete).toBe(true)
    expect(res.trailingSegment).toBeNull()
  })

  it('splits completed paragraphs separated by blank lines into stable segments', () => {
    const content = 'First paragraph.\n\nSecond paragraph.\n\nTrailing incomplete'
    const res = splitMarkdownSegments(content, false)

    expect(res.stableSegments.length).toBe(2)
    expect(res.stableSegments[0].text.trim()).toBe('First paragraph.')
    expect(res.stableSegments[0].isComplete).toBe(true)
    expect(res.stableSegments[1].text.trim()).toBe('Second paragraph.')
    expect(res.stableSegments[1].isComplete).toBe(true)

    expect(res.trailingSegment).not.toBeNull()
    expect(res.trailingSegment?.text).toBe('Trailing incomplete')
    expect(res.trailingSegment?.isComplete).toBe(false)
  })

  it('preserves code fences with inner blank lines as a single stable segment', () => {
    const content = [
      'Intro paragraph.',
      '',
      '```python',
      'def foo():',
      '',
      '    x = 1',
      '    return x',
      '```',
      '',
      'Next paragraph being typed...',
    ].join('\n')

    const res = splitMarkdownSegments(content, false)

    expect(res.stableSegments.length).toBe(2)
    expect(res.stableSegments[0].text.trim()).toBe('Intro paragraph.')

    // Code block must contain the inner blank line and closing fence
    const codeSegment = res.stableSegments[1]
    expect(codeSegment.isCodeBlock).toBe(true)
    expect(codeSegment.codeLanguage).toBe('python')
    expect(codeSegment.isComplete).toBe(true)
    expect(codeSegment.text).toContain('def foo():\n\n    x = 1')
    expect(codeSegment.text).toContain('```')

    expect(res.trailingSegment?.text).toBe('Next paragraph being typed...')
  })

  it('keeps an unclosed code block in the trailing segment with isComplete: false (deferred highlight)', () => {
    const content = [
      'Intro paragraph.',
      '',
      '```typescript',
      'interface State {',
      '  count: number',
    ].join('\n')

    const res = splitMarkdownSegments(content, false)

    expect(res.stableSegments.length).toBe(1)
    expect(res.stableSegments[0].text.trim()).toBe('Intro paragraph.')

    expect(res.trailingSegment).not.toBeNull()
    expect(res.trailingSegment?.isCodeBlock).toBe(true)
    expect(res.trailingSegment?.codeLanguage).toBe('typescript')
    expect(res.trailingSegment?.isComplete).toBe(false)
    expect(res.trailingSegment?.text).toBe('```typescript\ninterface State {\n  count: number')
  })

  it('handles 4-backtick code fences containing 3 backticks without premature closing', () => {
    const content = [
      '````markdown',
      '```python',
      'print("nested")',
      '```',
      '````',
      '',
      'After code.',
    ].join('\n')

    const res = splitMarkdownSegments(content, false)

    expect(res.stableSegments.length).toBe(1)
    expect(res.stableSegments[0].isCodeBlock).toBe(true)
    expect(res.stableSegments[0].text).toContain('```python\nprint("nested")\n```')
    expect(res.stableSegments[0].text).toContain('````')
    expect(res.trailingSegment?.text).toBe('After code.')
  })

  it('handles tilde code fences (~)', () => {
    const content = [
      '~~~bash',
      'echo hello',
      '~~~',
      '',
      'Next.',
    ].join('\n')

    const res = splitMarkdownSegments(content, false)
    expect(res.stableSegments.length).toBe(1)
    expect(res.stableSegments[0].isCodeBlock).toBe(true)
    expect(res.stableSegments[0].codeLanguage).toBe('bash')
    expect(res.stableSegments[0].text).toContain('echo hello')
  })

  it('keeps active GFM tables intact in the trailing segment while streaming rows', () => {
    // Table is streaming — rows arrive but no blank line yet
    const streamingTable = [
      '| Header 1 | Header 2 |',
      '|----------|----------|',
      '| Val 1    | Val 2    |',
      '| Val 3    | Val 4    |',
    ].join('\n')

    const res = splitMarkdownSegments(streamingTable, false)

    // Table is still streaming, so it must not be prematurely sealed into broken pieces
    expect(res.stableSegments.length).toBe(0)
    expect(res.trailingSegment).not.toBeNull()
    expect(res.trailingSegment?.text).toContain('| Header 1 | Header 2 |')
    expect(res.trailingSegment?.text).toContain('| Val 3    | Val 4    |')
    expect(res.trailingSegment?.isComplete).toBe(false)
  })

  it('seals a GFM table into a single stable segment once a blank line follows', () => {
    const completedTable = [
      '| Col A | Col B |',
      '|-------|-------|',
      '| 1     | 2     |',
      '| 3     | 4     |',
      '',
      'Text following table.',
    ].join('\n')

    const res = splitMarkdownSegments(completedTable, false)

    expect(res.stableSegments.length).toBe(1)
    const tableSeg = res.stableSegments[0]
    expect(tableSeg.isComplete).toBe(true)
    expect(tableSeg.text).toContain('| Col A | Col B |')
    expect(tableSeg.text).toContain('| 3     | 4     |')

    expect(res.trailingSegment?.text).toBe('Text following table.')
  })

  it('preserves loose lists across blank lines as a single block', () => {
    const content = [
      '- Item 1',
      '',
      '  Sub-detail for item 1',
      '',
      '- Item 2',
      '',
      'End of list paragraph.',
    ].join('\n')

    const res = splitMarkdownSegments(content, false)

    // The entire loose list should be in stableSegments[0]
    expect(res.stableSegments.length).toBe(1)
    expect(res.stableSegments[0].text).toContain('- Item 1')
    expect(res.stableSegments[0].text).toContain('- Item 2')

    expect(res.trailingSegment?.text).toBe('End of list paragraph.')
  })

  it('handles headings followed by paragraphs', () => {
    const content = [
      '# Main Title',
      '',
      'Paragraph text under title.',
    ].join('\n')

    const res = splitMarkdownSegments(content, false)
    expect(res.stableSegments.length).toBe(1)
    expect(res.stableSegments[0].text.trim()).toBe('# Main Title')
    expect(res.trailingSegment?.text).toBe('Paragraph text under title.')
  })
})

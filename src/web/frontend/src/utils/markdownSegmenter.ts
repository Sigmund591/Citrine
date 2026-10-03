// Citrine Web UI — Incremental Markdown Segmenter
// ─────────────────────────────────────────────────────────────────────────────
// Splits streaming markdown content into stable, completed segments
// (closed paragraphs, completed code fences, complete tables, finished lists)
// and an unclosed trailing segment.
//
// Stable segments are memoized so React never re-parses them on subsequent ticks.
// Only the trailing open segment is re-parsed as new tokens arrive.
// Highlighting (rehype-highlight) is deferred on open code blocks until closed
// or stream is finalized.
// Tables spanning boundaries are kept intact to preserve remark-gfm rendering.
// ─────────────────────────────────────────────────────────────────────────────

export interface MarkdownSegment {
  id: string
  text: string
  isComplete: boolean
  isCodeBlock: boolean
  codeLanguage?: string
}

export interface SegmentationResult {
  stableSegments: MarkdownSegment[]
  trailingSegment: MarkdownSegment | null
  allSegments: MarkdownSegment[]
}

// ── Pattern detectors ────────────────────────────────────────────────────────

const CODE_FENCE_START = /^[ ]{0,3}(`{3,}|~{3,})(.*)$/
const CODE_FENCE_END = /^[ ]{0,3}(`{3,}|~{3,})[ \t]*$/
const TABLE_DELIMITER = /^[ ]{0,3}\|?([ \t]*:?-+:?[ \t]*\|)+[ \t]*:?-+:?[ \t]*\|?[ \t]*$/
const LIST_MARKER = /^[ ]{0,3}(?:[-*+]|\d{1,9}[.)])[ \t]+/
const LIST_CONTINUATION = /^[ ]{2,}|\t/
const HEADING = /^[ ]{0,3}#{1,6}[ \t]/
const BLOCKQUOTE = /^[ ]{0,3}>/
const THEMATIC_BREAK = /^[ ]{0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$/

function isCodeFenceStart(line: string): { char: string; length: number; lang: string } | null {
  const match = line.match(CODE_FENCE_START)
  if (!match) return null
  const fence = match[1]
  const char = fence[0]
  // In CommonMark, backtick info string cannot contain backticks
  if (char === '`' && match[2].includes('`')) return null
  const lang = match[2].trim().split(/\s+/)[0] || ''
  return { char, length: fence.length, lang }
}

function isCodeFenceEnd(line: string, char: string, length: number): boolean {
  const match = line.match(CODE_FENCE_END)
  if (!match) return false
  return match[1][0] === char && match[1].length >= length
}

function isTableDelimiter(line: string): boolean {
  return TABLE_DELIMITER.test(line) && line.includes('-')
}

function isTableRow(line: string): boolean {
  const trimmed = line.trim()
  return trimmed.startsWith('|') || (line.includes('|') && trimmed.endsWith('|'))
}

function isListMarker(line: string): boolean {
  return LIST_MARKER.test(line)
}

function isListContinuation(line: string): boolean {
  return LIST_CONTINUATION.test(line)
}

function isHeading(line: string): boolean {
  return HEADING.test(line)
}

function isBlockquote(line: string): boolean {
  return BLOCKQUOTE.test(line)
}

function isThematicBreak(line: string): boolean {
  return THEMATIC_BREAK.test(line)
}

function isBlank(line: string): boolean {
  return line.trim().length === 0
}

/**
 * Splits markdown content into stable completed segments and a trailing open segment.
 *
 * @param content Raw markdown string (must be sanitized if top-level code wrapped)
 * @param finalized True if the stream has finished (no more tokens expected)
 */
export function splitMarkdownSegments(content: string, finalized = false): SegmentationResult {
  if (!content || !content.trim()) {
    return {
      stableSegments: [],
      trailingSegment: null,
      allSegments: [],
    }
  }

  const lines = content.split('\n')
  // If content ends with a trailing newline, the last empty string represents
  // the newline of the preceding line, not a blank line.
  if (lines.length > 1 && lines[lines.length - 1] === '') {
    lines.pop()
  }

  const stableSegments: MarkdownSegment[] = []
  let segmentIndex = 0

  let currentLines: string[] = []
  type BlockKind = 'code' | 'table' | 'list' | 'heading' | 'blockquote' | 'thematic' | 'paragraph'
  let currentKind: BlockKind | null = null
  let codeFenceInfo: { char: string; length: number; lang: string } | null = null

  function emitStableSegment(isCode: boolean, lang?: string) {
    if (currentLines.length === 0) return
    const text = currentLines.join('\n') + '\n\n'
    stableSegments.push({
      id: `segment-${segmentIndex++}`,
      text,
      isComplete: true,
      isCodeBlock: isCode,
      codeLanguage: lang,
    })
    currentLines = []
    currentKind = null
    codeFenceInfo = null
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]

    // 1. Inside a code block
    if (currentKind === 'code' && codeFenceInfo) {
      currentLines.push(line)
      if (isCodeFenceEnd(line, codeFenceInfo.char, codeFenceInfo.length)) {
        // Closing fence encountered! Seal the code block
        const lang = codeFenceInfo.lang
        emitStableSegment(true, lang)
      }
      continue
    }

    // 2. Inside a table
    if (currentKind === 'table') {
      if (isTableRow(line) || isTableDelimiter(line)) {
        currentLines.push(line)
        continue
      }
      // Blank line or non-table line ends the table
      if (isBlank(line)) {
        emitStableSegment(false)
        continue
      }
      // Non-table line interrupts table
      emitStableSegment(false)
      // fall through to process `line` as start of a new block
    }

    // 3. Inside a list
    if (currentKind === 'list') {
      if (isListMarker(line) || isListContinuation(line)) {
        currentLines.push(line)
        continue
      }
      if (isBlank(line)) {
        // Check if list continues after blank line (loose list)
        let continues = false
        for (let j = i + 1; j < lines.length; j++) {
          if (isBlank(lines[j])) continue
          if (isListMarker(lines[j]) || isListContinuation(lines[j])) {
            continues = true
          }
          break
        }
        if (continues) {
          currentLines.push(line)
          continue
        }
        // List ended
        emitStableSegment(false)
        continue
      }
      // Non-list line ends list
      emitStableSegment(false)
      // fall through to start new block
    }

    // 4. Inside a blockquote
    if (currentKind === 'blockquote') {
      if (isBlockquote(line)) {
        currentLines.push(line)
        continue
      }
      if (isBlank(line)) {
        emitStableSegment(false)
        continue
      }
      // Lazy continuation or end
      currentLines.push(line)
      continue
    }

    // 5. Inside a paragraph
    if (currentKind === 'paragraph') {
      if (isBlank(line)) {
        emitStableSegment(false)
        continue
      }
      // Check for block starters that interrupt a paragraph
      const fence = isCodeFenceStart(line)
      if (fence) {
        emitStableSegment(false)
        currentKind = 'code'
        codeFenceInfo = fence
        currentLines = [line]
        continue
      }
      if (isHeading(line) || isThematicBreak(line)) {
        emitStableSegment(false)
        // fall through to start new block
      } else if (isTableRow(line) && i + 1 < lines.length && isTableDelimiter(lines[i + 1])) {
        emitStableSegment(false)
        // fall through to start table
      } else {
        currentLines.push(line)
        continue
      }
    }

    // 6. Starting a new block (currentKind === null)
    if (isBlank(line)) {
      continue
    }

    const fence = isCodeFenceStart(line)
    if (fence) {
      currentKind = 'code'
      codeFenceInfo = fence
      currentLines = [line]
      continue
    }

    if (isTableRow(line) && i + 1 < lines.length && isTableDelimiter(lines[i + 1])) {
      currentKind = 'table'
      currentLines = [line]
      continue
    }

    if (isListMarker(line)) {
      currentKind = 'list'
      currentLines = [line]
      continue
    }

    if (isHeading(line)) {
      currentLines = [line]
      // Heading is a single line block; if followed by newline/next line, seal
      if (i + 1 < lines.length) {
        emitStableSegment(false)
      } else {
        currentKind = 'heading'
      }
      continue
    }

    if (isThematicBreak(line)) {
      currentLines = [line]
      if (i + 1 < lines.length) {
        emitStableSegment(false)
      } else {
        currentKind = 'thematic'
      }
      continue
    }

    if (isBlockquote(line)) {
      currentKind = 'blockquote'
      currentLines = [line]
      continue
    }

    // Default to paragraph
    currentKind = 'paragraph'
    currentLines = [line]
  }

  // Handle remaining buffered lines
  let trailingSegment: MarkdownSegment | null = null

  if (currentLines.length > 0) {
    const trailingText = currentLines.join('\n')
    if (trailingText.trim()) {
      if (finalized) {
        // Stream finished: trailing content becomes the final stable segment
        stableSegments.push({
          id: `segment-${segmentIndex++}`,
          text: trailingText,
          isComplete: true,
          isCodeBlock: currentKind === 'code',
          codeLanguage: codeFenceInfo?.lang,
        })
      } else {
        trailingSegment = {
          id: `segment-${segmentIndex}`,
          text: trailingText,
          isComplete: false,
          isCodeBlock: currentKind === 'code',
          codeLanguage: codeFenceInfo?.lang,
        }
      }
    }
  }

  const allSegments = trailingSegment
    ? [...stableSegments, trailingSegment]
    : [...stableSegments]

  return {
    stableSegments,
    trailingSegment,
    allSegments,
  }
}

// Read-file badge metadata. History is derived from timeline order, never cached globally.
import type { Block } from '../types'

export function isTruncatedOutput(stdout: string): boolean {
  return stdout.includes('LINES TRUNCATED') && (
    stdout.includes('hidden to save context space') ||
    stdout.includes('To read the middle') ||
    stdout.includes('<system_notice>') ||
    stdout.includes('CHARACTERS TRUNCATED')
  )
}

// Lexical POSIX identity, preserving absolute/relative and case distinctions.
// Without a workspace root or filesystem access, suffixes and symlinks are not aliases.
function canonicalFilePath(path: string): string {
  const absolute = path.startsWith('/')
  const parts: string[] = []
  for (const part of path.split('/')) {
    if (!part || part === '.') continue
    if (part === '..') {
      if (parts.length && parts[parts.length - 1] !== '..') parts.pop()
      else if (!absolute) parts.push(part)
    } else {
      parts.push(part)
    }
  }
  return (absolute ? '/' : '') + parts.join('/')
}

export function extractFilePath(target: string, stdout: string): string {
  // Only the leading read_file header is metadata; body text may contain path= or headers.
  // The backend header is `--- path (Lines X-Y of N) ---` (file_ops.py).
  const header = stdout.match(/^---\s+(.+?)\s+\(Lines\s+\d+\s*-\s*\d+(?:\s+of\s+\d+)?\)/)
  const path = header?.[1] ?? target
    .replace(/\s+new\s*!$/i, '')
    .replace(/\s*\((?:Lines.*?|Entire File)\)$/, '')
  return canonicalFilePath(path.trim())
}

export function matchesTruncatedFile(filePath: string, truncatedFiles?: ReadonlySet<string>): boolean {
  if (!filePath || !truncatedFiles) return false
  const identity = canonicalFilePath(filePath)
  // Normalize callers' seed paths too, but never match a basename or path suffix.
  for (const path of truncatedFiles) {
    if (canonicalFilePath(path) === identity) return true
  }
  return false
}

export function readStartLine(target: string, stdout: string): number | undefined {
  // The backend header is `--- path (Lines X-Y of N) ---` (file_ops.py).
  const header = stdout.match(/^---\s+.+?\s+\(Lines\s+(\d+)\s*-\s*\d+(?:\s+of\s+\d+)?\)/)
  const range = header ?? target.match(/\(Lines\s+(\d+)\s*(?:→|-)\s*[^)]*\)$/)
  return range ? Number(range[1]) : undefined
}

export function isSuccessfulRead(name: string, status: string, stdout: string, decision?: string): boolean {
  return name === 'read_file' && status === 'success' &&
    decision !== 'pending' && decision !== 'rejected' &&
    !/^\s*(?:\[ERROR\]|\[TOOL ERROR\]|\[SYSTEM NOTICE\] <error>|\[TOOL SKIPPED\])/.test(stdout)
}

/** Snapshot history BEFORE each group (turns or single blocks); never mutate a prior snapshot. */
export function truncatedFilesBefore(
  groups: readonly (readonly Block[])[],
  initial?: ReadonlySet<string>,
): ReadonlySet<string>[] {
  let seen: ReadonlySet<string> = new Set(initial)
  return groups.map((blocks) => {
    const preceding = seen
    for (const block of blocks) {
      if (block.kind !== 'tool' ||
        !isSuccessfulRead(block.name, block.status, block.stdout, block.approval?.decision) ||
        !isTruncatedOutput(block.stdout)) continue
      const path = extractFilePath(block.target, block.stdout)
      if (path && !seen.has(path)) seen = new Set(seen).add(path)
    }
    return preceding
  })
}

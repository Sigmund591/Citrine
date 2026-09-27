// Citrine Web UI — ToolTerminal Component
// Collapsible tool execution panel using Radix Collapsible.
// Unifies standard tool execution and Human-in-the-Loop approval gating into a single dynamic card.

import { useState, useMemo, useEffect, useRef, useCallback } from 'react'
import * as Collapsible from '@radix-ui/react-collapsible'
import type { ToolApprovalInfo } from '../types'
import {
  InteractiveApprovalReview,
  DiffViewer,
  computeDiffStats,
} from './ApprovalGate'

export function isTruncatedOutput(stdout: string): boolean {
  if (!stdout) return false
  return (
    stdout.includes('LINES TRUNCATED') &&
    (stdout.includes('hidden to save context space') ||
      stdout.includes('To read the middle') ||
      stdout.includes('<system_notice>') ||
      stdout.includes('CHARACTERS TRUNCATED'))
  )
}

export function extractFilePath(target: string, stdout: string): string {
  const headerMatch = stdout.match(/^---\s+(.*?)\s+\(Lines\s+/m)
  if (headerMatch && headerMatch[1]) return headerMatch[1].trim()
  const noticeMatch = stdout.match(/path=['"]([^'"]+)['"]/)
  if (noticeMatch && noticeMatch[1]) return noticeMatch[1].trim()
  return target
    .replace(/\s*\((?:Lines.*?|Entire File)\)$/, '')
    .replace(/\s+new\s*!$/i, '')
    .trim()
}

export function matchesTruncatedFile(filePath: string, truncatedFiles?: Set<string>): boolean {
  if (!filePath || !truncatedFiles || truncatedFiles.size === 0) return false
  if (truncatedFiles.has(filePath)) return true
  const norm = filePath.replace(/^\.\//, '')
  if (truncatedFiles.has(norm)) return true
  for (const tf of truncatedFiles) {
    const tfNorm = tf.replace(/^\.\//, '')
    if (tfNorm === norm) return true
    if (norm.endsWith('/' + tfNorm) || tfNorm.endsWith('/' + norm)) return true
  }
  return false
}

export interface ToolTerminalProps {
  toolCallId?: string
  name: string
  target: string
  stdout: string
  status: 'running' | 'success' | 'error'
  approval?: ToolApprovalInfo
  onApprovalDecision?: (toolCallId: string, decision: 'approve' | 'reject') => void
  truncatedFiles?: Set<string>
}

export default function ToolTerminal({
  toolCallId,
  name,
  target,
  stdout,
  status,
  approval,
  onApprovalDecision,
  truncatedFiles,
}: ToolTerminalProps) {
  // If an approval is pending, directly show the interactive review card
  if (approval?.decision === 'pending') {
    return (
      <InteractiveApprovalReview
        toolCallId={toolCallId || ''}
        name={name}
        target={target}
        arguments={approval.arguments || {}}
        diff={approval.diff}
        onDecision={onApprovalDecision}
      />
    )
  }

  // Extract embedded diff from stdout if approval?.diff is missing (e.g. on session reload)
  const extractedDiff = useMemo(() => {
    if (approval?.diff) return approval.diff
    const match = stdout.match(/```diff\n([\s\S]*?)\n```/)
    return match ? match[1] : undefined
  }, [approval?.diff, stdout])

  const effectiveDiff = approval?.diff || extractedDiff

  // Resolved / Standard Tool display
  const [open, setOpen] = useState(false)
  const [activeTab, setActiveTab] = useState<'diff' | 'output'>(
    effectiveDiff ? 'diff' : 'output',
  )
  const [showRejectedDiff, setShowRejectedDiff] = useState(false)
  const stdoutPreRef = useRef<HTMLPreElement>(null)
  const userScrolledUpStdoutRef = useRef(false)

  const handleStdoutScroll = useCallback(() => {
    const el = stdoutPreRef.current
    if (!el) return
    const threshold = 35 // px from bottom
    const isAtBottom = el.scrollHeight - el.scrollTop - el.clientHeight < threshold
    userScrolledUpStdoutRef.current = !isAtBottom
  }, [])

  // Auto-scroll terminal results to bottom as stdout streams in or when tab/accordion opens
  useEffect(() => {
    if (!open || userScrolledUpStdoutRef.current) return
    const el = stdoutPreRef.current
    if (!el) return
    el.scrollTop = el.scrollHeight
  }, [stdout, open, activeTab])

  // Top-and-bottom truncation check
  const isReadTopBottom = useMemo(() => {
    if (name !== 'read_file') return false
    return isTruncatedOutput(stdout)
  }, [name, stdout])

  // Current file path for read_file
  const currentFilePath = useMemo(() => {
    if (name !== 'read_file') return ''
    return extractFilePath(target, stdout)
  }, [name, target, stdout])

  // "Read the Middle" check:
  // Must ONLY appear when Citrine read the truncated output previously (matchesTruncatedFile),
  // and is now reading non-top lines (start_line > 1), and is not itself an error.
  const isReadMiddle = useMemo(() => {
    if (name !== 'read_file' || isReadTopBottom) return false
    if (
      stdout.startsWith('[ERROR]') ||
      stdout.startsWith('[TOOL ERROR]') ||
      stdout.startsWith('[SYSTEM NOTICE] <error>')
    ) {
      return false
    }
    if (!currentFilePath || !matchesTruncatedFile(currentFilePath, truncatedFiles)) {
      return false
    }
    // Must be reading non-top lines (start_line > 1) — NOT Citrine deciding to read top line itself
    const targetMatch = target.match(/\(Lines\s+(\d+)→/)
    if (targetMatch && parseInt(targetMatch[1], 10) > 1) {
      return true
    }
    const headerMatch = stdout.match(/^---\s+.*?\s+\(Lines\s+(\d+)-/m)
    if (headerMatch && parseInt(headerMatch[1], 10) > 1) {
      return true
    }
    return false
  }, [name, isReadTopBottom, stdout, currentFilePath, truncatedFiles, target])

  const isRejected =
    approval?.decision === 'rejected' ||
    (status === 'error' && stdout.includes('[TOOL SKIPPED]'))
  const isRunning = status === 'running' && !isRejected
  const isSuccess =
    !isRunning &&
    (status === 'success' || isReadTopBottom || isReadMiddle) &&
    !isRejected
  const isFailed =
    !isRunning &&
    status === 'error' &&
    !isRejected &&
    !isReadTopBottom &&
    !isReadMiddle

  const isNewFile =
    (name === 'write_file' && target.toLowerCase().includes('new !')) ||
    stdout.startsWith('[SYSTEM SUCCESS: NEW FILE') ||
    stdout.startsWith('[NEW FILE')

  const isFileEdit =
    Boolean(effectiveDiff) || name === 'multi_edit' || name === 'write_file'

  // Clean target to strip trailing " new !" for base display
  const cleanTarget = target.replace(/\s+new\s*!$/i, '')
  const displayTarget =
    cleanTarget.length > 50 ? '…' + cleanTarget.slice(-47) : cleanTarget

  // Strip system message header so pure content is displayed in green
  const contentToDisplay = isNewFile
    ? stdout
        .replace(/^\[SYSTEM SUCCESS: NEW FILE[^\]]*\]\s*/i, '')
        .replace(/^\[NEW FILE[^\]]*\]\s*/i, '')
    : stdout

  const diffStats = useMemo(() => {
    if (effectiveDiff) return computeDiffStats(effectiveDiff)
    if (isNewFile && contentToDisplay) {
      const lines = contentToDisplay.trim().split('\n').filter(Boolean).length
      return { additions: lines, deletions: 0 }
    }
    return null
  }, [effectiveDiff, isNewFile, contentToDisplay])

  const isApproved =
    approval?.decision === 'approved' ||
    (!approval && isSuccess && (isFileEdit || name === 'run_bash_command' || name === 'run_python_snippet'))

  // Status visual attributes
  const icon = isRejected || isFailed ? '✗' : isSuccess ? '✓' : '⚙'
  const iconColor =
    isRejected || isFailed
      ? 'text-danger'
      : isSuccess
        ? 'text-success'
        : 'text-primary animate-pulse-subtle'
  const borderClass =
    isRejected || isFailed
      ? 'border-danger/30'
      : isSuccess
        ? 'border-success/30'
        : 'border-primary/30'
  const bgClass =
    isRejected || isFailed
      ? 'bg-danger/5 hover:bg-danger/10'
      : isSuccess
        ? 'bg-success/5 hover:bg-success/10'
        : 'bg-primary/5 hover:bg-primary/10'

  let statusBadge = null
  if (isRejected) {
    statusBadge = (
      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-danger/20 text-danger border border-danger/30 font-medium">
        {isFileEdit ? 'Changes Rejected (File Untouched)' : 'Rejected'}
      </span>
    )
  } else if (isFailed) {
    statusBadge = (
      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-danger/20 text-danger border border-danger/30 font-medium">
        Failed
      </span>
    )
  } else if (isRunning && approval?.decision === 'approved') {
    statusBadge = (
      <span className="font-mono text-[10px] font-medium px-1.5 py-0.5 rounded bg-primary/20 text-primary border border-primary/30">
        Executing…
      </span>
    )
  } else if (isReadTopBottom) {
    statusBadge = (
      <span className="font-mono text-[10px] font-medium px-1.5 py-0.5 rounded bg-success/15 text-success border border-success/30">
        Read Top and Bottom
      </span>
    )
  } else if (isReadMiddle) {
    statusBadge = (
      <span className="font-mono text-[10px] font-medium px-1.5 py-0.5 rounded bg-success/15 text-success border border-success/30">
        Read the Middle
      </span>
    )
  } else if (isNewFile) {
    statusBadge = (
      <span className="flex items-center gap-1.5">
        <span className="font-mono text-[10px] font-bold px-1.5 py-0.5 rounded bg-success/20 text-success border border-success/30">
          new !
        </span>
        {isApproved && (
          <span className="font-mono text-[10px] font-medium px-1.5 py-0.5 rounded bg-success/15 text-success border border-success/30">
            New File Created
          </span>
        )}
      </span>
    )
  } else if (isApproved) {
    statusBadge = (
      <span className="font-mono text-[10px] font-medium px-1.5 py-0.5 rounded bg-success/15 text-success border border-success/30">
        {isFileEdit ? 'Changes Accepted' : 'Approved'}
      </span>
    )
  }


  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className="animate-fade-in my-0.5">
      <Collapsible.Trigger asChild>
        <button
          className={`flex items-center gap-2 w-full px-3 py-1.5 text-left border rounded transition-colors duration-150 cursor-pointer group ${borderClass} ${bgClass}`}
        >
          <span
            className="text-[10px] text-dim transition-transform duration-200"
            style={{ transform: open ? 'rotate(90deg)' : 'rotate(0deg)' }}
          >
            ▶
          </span>
          <span className={`text-[10px] font-bold ${iconColor}`}>{icon}</span>
          <span className="text-[10px] font-mono font-medium text-primary-dim tracking-wide">
            {name}
          </span>
          {displayTarget && (
            <span className="text-[10px] font-mono text-dim truncate max-w-[280px]">
              ({displayTarget})
            </span>
          )}
          {statusBadge}
          {diffStats && (
            <span className="flex items-center gap-1.5 ml-auto text-[10px] font-mono font-semibold">
              <span className="text-success font-semibold">+{diffStats.additions}</span>
              <span className="text-danger font-semibold">-{diffStats.deletions}</span>
            </span>
          )}
        </button>
      </Collapsible.Trigger>

      <Collapsible.Content className="overflow-hidden data-[state=open]:animate-fade-in">
        {isRejected ? (
          <div className="mx-3 my-1.5 rounded bg-danger/5 border-l-2 border-danger/40 p-3 font-mono text-xs space-y-2">
            <div className="flex items-center gap-2 text-danger font-semibold text-xs">
              <span>🛡️</span>
              <span>Changes Rejected (File Untouched)</span>
            </div>
            <p className="text-dim text-[11px] leading-relaxed">
              Execution was skipped by user request. Disk state remains completely untouched.
            </p>
            {stdout && (
              <pre className="text-dim text-[10px] bg-bg/80 p-2 rounded border border-rule-subtle overflow-x-auto whitespace-pre-wrap">
                {stdout}
              </pre>
            )}
            {effectiveDiff && (
              <div className="pt-1">
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    setShowRejectedDiff((prev) => !prev)
                  }}
                  className="text-[10px] text-dim hover:text-text flex items-center gap-1 transition-colors cursor-pointer"
                >
                  <span>{showRejectedDiff ? '▼' : '▶'}</span>
                  <span>{showRejectedDiff ? 'Hide' : 'Inspect'} Proposed Diff</span>
                </button>
                {showRejectedDiff && (
                  <div className="mt-2">
                    <DiffViewer diff={effectiveDiff} />
                  </div>
                )}
              </div>
            )}
          </div>
        ) : isNewFile && isSuccess ? (
          <div className="mx-3 my-1.5 rounded bg-surface border-l-2 border-success/40 overflow-hidden">
            <div className="p-3 max-h-[400px] overflow-y-auto bg-success/5 font-mono">
              <div className="flex items-center justify-between pb-2 mb-2 border-b border-success/20 text-[10px] text-success">
                <span className="font-semibold">📄 {cleanTarget} (New File)</span>
                <span className="text-dim text-[10px]">
                  {contentToDisplay ? contentToDisplay.split('\n').length : 0} lines
                </span>
              </div>
              <pre className="text-xs text-success leading-relaxed whitespace-pre-wrap break-words select-text font-mono">
                {contentToDisplay || (isRunning ? '…' : '(empty file)')}
              </pre>
            </div>
          </div>
        ) : effectiveDiff ? (
          <div className="mx-3 my-1.5 rounded bg-surface border-l-2 border-success/40 overflow-hidden">
            <div className="flex items-center justify-between px-3 py-1.5 bg-bg/80 border-b border-rule-subtle text-[11px] font-mono">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setActiveTab('diff')}
                  className={`px-2 py-0.5 rounded cursor-pointer transition-colors ${
                    activeTab === 'diff'
                      ? 'bg-accent/20 text-accent font-semibold'
                      : 'text-dim hover:text-text'
                  }`}
                >
                  Diff {diffStats ? `(+${diffStats.additions} / -${diffStats.deletions})` : ''}
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab('output')}
                  className={`px-2 py-0.5 rounded cursor-pointer transition-colors ${
                    activeTab === 'output'
                      ? 'bg-accent/20 text-accent font-semibold'
                      : 'text-dim hover:text-text'
                  }`}
                >
                  Execution Output
                </button>
              </div>
              <span className="text-[10px] text-dim">{cleanTarget}</span>
            </div>

            <div className="p-2">
              {activeTab === 'diff' ? (
                <DiffViewer diff={effectiveDiff} />
              ) : (
                <pre
                  ref={stdoutPreRef}
                  onScroll={handleStdoutScroll}
                  className="text-xs font-mono text-dim leading-relaxed whitespace-pre-wrap break-words p-2 max-h-[380px] overflow-y-auto"
                >
                  {stdout || '(no output)'}
                </pre>
              )}
            </div>
          </div>
        ) : (
          <div className={`mx-3 my-1.5 rounded bg-surface border-l-2 ${borderClass} overflow-hidden`}>
            <pre
              ref={stdoutPreRef}
              onScroll={handleStdoutScroll}
              className="text-xs font-mono text-dim leading-relaxed whitespace-pre-wrap break-words p-3 max-h-[400px] overflow-y-auto"
            >
              {stdout || (isRunning ? '…' : '(no output)')}
            </pre>
          </div>
        )}
      </Collapsible.Content>
    </Collapsible.Root>
  )
}


// Citrine Web UI — ApprovalGate Component
// Interactive Human-in-the-Loop approval card for gated tools and code diff reviews.

import { useState, useMemo } from 'react'

interface ApprovalGateProps {
  toolCallId: string
  name: string
  target: string
  arguments: Record<string, unknown>
  diff?: string
  decision: 'pending' | 'approved' | 'rejected'
  onDecision?: (toolCallId: string, decision: 'approve' | 'reject') => void
}

export default function ApprovalGate({
  toolCallId,
  name,
  target,
  arguments: args,
  diff,
  decision,
  onDecision,
}: ApprovalGateProps) {
  const [showDetails, setShowDetails] = useState(false)
  const isFileEdit = Boolean(diff) || name === 'multi_edit' || name === 'write_file'

  const isTargetNew = target.toLowerCase().includes('new !')
  const cleanTarget = target.replace(/\s+new\s*!$/i, '')
  const displayTarget = cleanTarget.length > 100 ? cleanTarget.slice(0, 97) + '…' : cleanTarget

  // Calculate additions & deletions statistics from diff
  const diffStats = useMemo(() => {
    if (!diff) return null
    let additions = 0
    let deletions = 0
    for (const line of diff.split('\n')) {
      if (line.startsWith('+') && !line.startsWith('+++')) additions++
      else if (line.startsWith('-') && !line.startsWith('---')) deletions++
    }
    return { additions, deletions }
  }, [diff])

  // ── Render: Decision Made ──────────────────────────────────────────

  if (decision === 'approved') {
    return (
      <div className="flex items-center gap-2 my-1 px-3 py-1.5 rounded bg-success/10 border border-success/30 text-success text-[11px] font-mono animate-fade-in">
        <span className="font-bold">✓</span>
        <span className="font-medium text-text-bright">
          {isFileEdit ? (isTargetNew ? 'New File Created' : 'Changes Accepted') : 'Approved'}
        </span>
        <span className="text-dim">·</span>
        <span className="text-primary-dim">{name}</span>
        {displayTarget && (
          <span className="text-dim truncate max-w-[300px]">({displayTarget})</span>
        )}
        {isTargetNew && (
          <span className="font-mono text-[10px] font-bold px-1.5 py-0.5 rounded bg-success/20 text-success border border-success/30">
            new !
          </span>
        )}
        {diffStats && (
          <span className="flex items-center gap-1.5 ml-auto text-[10px]">
            <span className="text-success font-semibold">+{diffStats.additions}</span>
            <span className="text-danger font-semibold">-{diffStats.deletions}</span>
          </span>
        )}
      </div>
    )
  }

  if (decision === 'rejected') {
    return (
      <div className="flex items-center gap-2 my-1 px-3 py-1.5 rounded bg-danger/10 border border-danger/30 text-danger text-[11px] font-mono animate-fade-in">
        <span className="font-bold">✗</span>
        <span className="font-medium text-text-bright">
          {isFileEdit ? 'Changes Rejected (File Untouched)' : 'Rejected'}
        </span>
        <span className="text-dim">·</span>
        <span className="text-primary-dim">{name}</span>
        {displayTarget && (
          <span className="text-dim truncate max-w-[300px]">({displayTarget})</span>
        )}
      </div>
    )
  }

  // ── Render: Pending Code Diff Review Card ──────────────────────────

  const hasArgs = args && Object.keys(args).length > 0

  if (isFileEdit && diff) {
    const diffLines = diff.split('\n')

    return (
      <div className="my-3 mx-1 rounded-lg border border-accent/40 bg-surface/95 shadow-xl shadow-accent/5 overflow-hidden animate-fade-in">
        {/* Top Header Banner */}
        <div className="flex items-center justify-between px-3.5 py-2.5 bg-accent/10 border-b border-accent/20">
          <div className="flex items-center gap-2.5">
            <span className="inline-block w-2.5 h-2.5 rounded-full bg-accent animate-pulse" />
            <span className="text-[11px] font-semibold text-accent tracking-wider uppercase font-mono">
              Review Proposed Changes
            </span>
          </div>

          <div className="flex items-center gap-2">
            {diffStats && (
              <div className="flex items-center gap-1 font-mono text-[11px] px-2 py-0.5 rounded bg-bg/80 border border-rule-subtle">
                <span className="text-success font-semibold">+{diffStats.additions}</span>
                <span className="text-dim">/</span>
                <span className="text-danger font-semibold">-{diffStats.deletions}</span>
              </div>
            )}
            <span className="font-mono text-xs px-2 py-0.5 rounded bg-accent/15 text-accent border border-accent/30 font-medium">
              {name}
            </span>
            {isTargetNew && (
              <span className="font-mono text-[10px] font-bold px-1.5 py-0.5 rounded bg-success/20 text-success border border-success/30">
                new !
              </span>
            )}
          </div>
        </div>

        {/* Target File Indicator */}
        <div className="px-3.5 pt-3 pb-1 flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs font-mono text-text-bright">
            <span className="text-dim">📄</span>
            <span className="font-semibold select-all">{cleanTarget}</span>
            {isTargetNew && (
              <span className="font-mono text-[10px] font-bold px-1.5 py-0.5 rounded bg-success/20 text-success border border-success/30">
                new !
              </span>
            )}
          </div>
          <span className="text-[10px] font-mono text-dim">
            {isTargetNew
              ? 'Creating new file — inspect content before accepting'
              : 'Inspect diff before accepting write'}
          </span>
        </div>

        {/* Visual Syntax-Highlighted Diff Viewer */}
        <div className="px-3.5 py-2">
          <div className="max-h-[380px] overflow-auto rounded-md border border-rule-subtle bg-bg/95 font-mono text-xs select-text">
            <div className="py-1">
              {diffLines.map((line, idx) => {
                if (line.startsWith('@@')) {
                  return (
                    <div
                      key={idx}
                      className="px-3 py-1 bg-accent/10 text-accent font-semibold border-y border-accent/20 text-[11px] select-none tracking-tight my-0.5"
                    >
                      {line}
                    </div>
                  )
                }
                if (line.startsWith('+') && !line.startsWith('+++')) {
                  return (
                    <div
                      key={idx}
                      className="px-3 py-0.5 bg-success/15 text-success border-l-2 border-success leading-relaxed whitespace-pre-wrap break-all"
                    >
                      {line}
                    </div>
                  )
                }
                if (line.startsWith('-') && !line.startsWith('---')) {
                  return (
                    <div
                      key={idx}
                      className="px-3 py-0.5 bg-danger/15 text-danger border-l-2 border-danger leading-relaxed whitespace-pre-wrap break-all"
                    >
                      {line}
                    </div>
                  )
                }
                if (line.startsWith('---') || line.startsWith('+++')) {
                  return (
                    <div
                      key={idx}
                      className="px-3 py-0.5 text-dim font-mono text-[10px] select-none opacity-70"
                    >
                      {line}
                    </div>
                  )
                }
                return (
                  <div
                    key={idx}
                    className="px-3 py-0.5 text-text-bright/80 leading-relaxed whitespace-pre-wrap break-all"
                  >
                    {line}
                  </div>
                )
              })}
            </div>
          </div>
        </div>

        {/* Collapsible Tool Arguments */}
        {hasArgs && (
          <div className="px-3.5 py-1">
            <button
              type="button"
              onClick={() => setShowDetails((prev) => !prev)}
              className="text-[10px] font-mono text-dim hover:text-text flex items-center gap-1 transition-colors"
            >
              <span>{showDetails ? '▼' : '▶'}</span>
              <span>{showDetails ? 'Hide' : 'Inspect'} Raw Parameters</span>
            </button>
            {showDetails && (
              <pre className="mt-1 font-mono text-[11px] bg-bg/80 text-dim p-2 rounded border border-rule-subtle overflow-x-auto max-h-[140px]">
                {JSON.stringify(args, null, 2)}
              </pre>
            )}
          </div>
        )}

        {/* Action Buttons for Code Diff */}
        <div className="flex items-center justify-between px-3.5 py-3 bg-surface border-t border-rule-subtle/50">
          <span className="text-[11px] text-dim font-mono">
            Rejecting leaves the file on disk completely untouched.
          </span>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => onDecision?.(toolCallId, 'reject')}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-danger/15 hover:bg-danger/25 text-danger border border-danger/40 text-xs font-medium transition-all shadow-sm active:scale-95 cursor-pointer"
            >
              <span>✗</span>
              <span>Reject Changes</span>
            </button>
            <button
              type="button"
              onClick={() => onDecision?.(toolCallId, 'approve')}
              className="flex items-center gap-1.5 px-4 py-1.5 rounded-md bg-success/25 hover:bg-success/35 text-success border border-success/50 text-xs font-semibold transition-all shadow-sm active:scale-95 cursor-pointer shadow-success/10"
            >
              <span>✓</span>
              <span>Accept & Apply Changes</span>
            </button>
          </div>
        </div>
      </div>
    )
  }

  // ── Render: Standard Command Approval Card ─────────────────────────

  return (
    <div className="my-2.5 mx-1 rounded-lg border border-warning/40 bg-surface/95 shadow-lg shadow-warning/5 overflow-hidden animate-fade-in">
      {/* Top Banner */}
      <div className="flex items-center justify-between px-3.5 py-2 bg-warning/10 border-b border-warning/20">
        <div className="flex items-center gap-2">
          <span className="inline-block w-2 h-2 rounded-full bg-warning animate-pulse" />
          <span className="text-[11px] font-semibold text-warning tracking-wider uppercase font-mono">
            Approval Required
          </span>
        </div>
        <span className="font-mono text-xs px-2 py-0.5 rounded bg-warning/15 text-warning border border-warning/30 font-medium">
          {name}
        </span>
      </div>

      {/* Body */}
      <div className="p-3.5 space-y-3">
        {target ? (
          <div>
            <div className="text-[10px] font-mono uppercase text-dim mb-1">Target / Command</div>
            <pre className="font-mono text-xs bg-bg/90 text-text-bright p-2.5 rounded border border-rule-subtle overflow-x-auto whitespace-pre-wrap select-all leading-relaxed">
              {target}
            </pre>
          </div>
        ) : null}

        {/* Collapsible Arguments */}
        {hasArgs && (
          <div>
            <button
              type="button"
              onClick={() => setShowDetails((prev) => !prev)}
              className="text-[10px] font-mono text-dim hover:text-text flex items-center gap-1 transition-colors"
            >
              <span>{showDetails ? '▼' : '▶'}</span>
              <span>{showDetails ? 'Hide' : 'Inspect'} Parameters ({Object.keys(args).length})</span>
            </button>
            {showDetails && (
              <pre className="mt-1 font-mono text-[11px] bg-bg/80 text-dim p-2 rounded border border-rule-subtle overflow-x-auto max-h-[160px]">
                {JSON.stringify(args, null, 2)}
              </pre>
            )}
          </div>
        )}

        {/* Action Buttons */}
        <div className="flex items-center justify-end gap-2.5 pt-1 border-t border-rule-subtle/50">
          <button
            type="button"
            onClick={() => onDecision?.(toolCallId, 'reject')}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-danger/15 hover:bg-danger/25 text-danger border border-danger/40 text-xs font-medium transition-all shadow-sm active:scale-95 cursor-pointer"
          >
            <span>✗</span>
            <span>Reject</span>
          </button>
          <button
            type="button"
            onClick={() => onDecision?.(toolCallId, 'approve')}
            className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-md bg-success/20 hover:bg-success/30 text-success border border-success/40 text-xs font-medium transition-all shadow-sm active:scale-95 cursor-pointer"
          >
            <span>✓</span>
            <span>Approve & Execute</span>
          </button>
        </div>
      </div>
    </div>
  )
}

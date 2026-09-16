// Citrine Web UI — ApprovalGate Component
// Interactive Human-in-the-Loop approval card for gated tools (e.g. run_bash_command).

import { useState } from 'react'

interface ApprovalGateProps {
  toolCallId: string
  name: string
  target: string
  arguments: Record<string, unknown>
  decision: 'pending' | 'approved' | 'rejected'
  onDecision?: (toolCallId: string, decision: 'approve' | 'reject') => void
}

export default function ApprovalGate({
  toolCallId,
  name,
  target,
  arguments: args,
  decision,
  onDecision,
}: ApprovalGateProps) {
  const [showDetails, setShowDetails] = useState(false)

  // Truncate display target if very long
  const displayTarget = target.length > 100 ? target.slice(0, 97) + '…' : target

  if (decision === 'approved') {
    return (
      <div className="flex items-center gap-2 my-1 px-3 py-1.5 rounded bg-success/10 border border-success/30 text-success text-[11px] font-mono animate-fade-in">
        <span className="font-bold">✓</span>
        <span className="font-medium text-text-bright">Approved</span>
        <span className="text-dim">·</span>
        <span className="text-primary-dim">{name}</span>
        {displayTarget && (
          <span className="text-dim truncate max-w-[300px]">({displayTarget})</span>
        )}
      </div>
    )
  }

  if (decision === 'rejected') {
    return (
      <div className="flex items-center gap-2 my-1 px-3 py-1.5 rounded bg-danger/10 border border-danger/30 text-danger text-[11px] font-mono animate-fade-in">
        <span className="font-bold">✗</span>
        <span className="font-medium text-text-bright">Rejected</span>
        <span className="text-dim">·</span>
        <span className="text-primary-dim">{name}</span>
        {displayTarget && (
          <span className="text-dim truncate max-w-[300px]">({displayTarget})</span>
        )}
      </div>
    )
  }

  // Pending decision — Interactive Approval Card
  const hasArgs = args && Object.keys(args).length > 0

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

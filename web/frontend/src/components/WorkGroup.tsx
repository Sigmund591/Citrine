// Citrine Web UI — WorkGroup Component
// Collapsible container mirroring src/ui/widgets/work_group.py.
// Groups thinking blocks, tool terminals, and system notices between
// a user prompt and the final agent response.

import { useState, useEffect, useMemo } from 'react'
import * as Collapsible from '@radix-ui/react-collapsible'
import type { Block } from '../types'
import ThinkingBlock from './ThinkingBlock'
import ToolTerminal, { isTruncatedOutput, extractFilePath } from './ToolTerminal'
import SystemNotice from './SystemNotice'
import StreamingAgentBlock from './StreamingAgentBlock'

interface WorkGroupProps {
  blocks: Block[]
  finalized: boolean
  onApprovalDecision?: (toolCallId: string, decision: 'approve' | 'reject') => void
  truncatedFiles?: Set<string>
}

export default function WorkGroup({
  blocks,
  finalized,
  onApprovalDecision,
  truncatedFiles,
}: WorkGroupProps) {
  const [open, setOpen] = useState(true)

  const effectiveTruncatedFiles = useMemo(() => {
    const merged = new Set<string>(truncatedFiles || [])
    for (const b of blocks) {
      if (b.kind === 'tool' && b.name === 'read_file') {
        const stdout = b.stdout || ''
        if (isTruncatedOutput(stdout)) {
          const path = extractFilePath(b.target, stdout)
          if (path) merged.add(path)
        }
      }
    }
    return merged
  }, [blocks, truncatedFiles])

  const hasPendingApproval = useMemo(
    () => blocks.some((b) => b.kind === 'tool' && b.approval?.decision === 'pending'),
    [blocks],
  )

  // Auto-collapse when finalized, but force open when an approval is pending
  useEffect(() => {
    if (hasPendingApproval) {
      setOpen(true)
    } else if (finalized) {
      setOpen(false)
    }
  }, [finalized, hasPendingApproval])

  const toolCount = useMemo(
    () => blocks.filter((b) => b.kind === 'tool').length,
    [blocks],
  )

  const hasErrors = useMemo(
    () =>
      blocks.some(
        (b) =>
          b.kind === 'tool' &&
          (b.status === 'error' || b.approval?.decision === 'rejected'),
      ),
    [blocks],
  )

  // Don't render empty work groups
  if (blocks.length === 0) return null

  const summaryText = hasPendingApproval
    ? `⚡ Approval Needed (${toolCount} tool${toolCount !== 1 ? 's' : ''})`
    : finalized
      ? `✓ Completed (${toolCount} tool${toolCount !== 1 ? 's' : ''})`
      : `⧫ Working… (${toolCount} tool${toolCount !== 1 ? 's' : ''})`

  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className="my-1 animate-fade-in">
      <Collapsible.Trigger asChild>
        <button className="flex items-center gap-2 w-full px-4 py-1.5 text-left
                         hover:bg-surface-hover/30 transition-colors duration-150 group">
          <span className="text-xs text-dim transition-transform duration-200"
                style={{ transform: open ? 'rotate(90deg)' : 'rotate(0deg)' }}>
            ▶
          </span>
          <span className={`text-[10px] font-mono tracking-wider ${
            hasPendingApproval
              ? 'text-warning font-semibold animate-pulse'
              : finalized
                ? hasErrors ? 'text-warning' : 'text-dim'
                : 'text-dim animate-pulse-subtle'
          }`}>
            {summaryText}
          </span>
        </button>
      </Collapsible.Trigger>

      <Collapsible.Content className="overflow-hidden data-[state=open]:animate-fade-in">
        <div className="ml-4 border-l border-rule-subtle pl-1">
          {blocks.map((block, i) => {
            switch (block.kind) {
              case 'thinking': {
                const isDuplicate = blocks.slice(0, i).some(
                  (prev) => prev.kind === 'thinking' && prev.content.trim() === block.content.trim(),
                )
                if (isDuplicate) return null
                return (
                  <ThinkingBlock
                    key={`think-${i}`}
                    title={block.title}
                    content={block.content}
                    finalized={block.finalized}
                  />
                )
              }
              case 'tool':
                return (
                  <ToolTerminal
                    key={`tool-${block.toolCallId}`}
                    toolCallId={block.toolCallId}
                    name={block.name}
                    target={block.target}
                    stdout={block.stdout}
                    status={block.status}
                    approval={block.approval}
                    onApprovalDecision={onApprovalDecision}
                    truncatedFiles={effectiveTruncatedFiles}
                  />
                )
              case 'notice':
                return (
                  <SystemNotice
                    key={`notice-${i}`}
                    text={block.text}
                    level={block.level}
                  />
                )
              case 'agent':
                return (
                  <StreamingAgentBlock
                    key={`agent-${i}`}
                    content={block.content}
                    title={block.title}
                    finalized={block.finalized}
                  />
                )
              case 'directory_tree':
                return (
                  <div key={`tree-${i}`} className="mx-3 mb-2">
                    <div className="text-[10px] text-accent font-mono mb-1">📁 {block.path}</div>
                    <pre className="text-xs text-dim font-mono bg-surface rounded p-2 max-h-[200px] overflow-y-auto">
                      {block.content}
                    </pre>
                  </div>
                )
              default:
                return null
            }
          })}
        </div>
      </Collapsible.Content>
    </Collapsible.Root>
  )
}


// Citrine Web UI — ToolTerminal Component
// Collapsible tool execution panel using Radix Collapsible.
// Mirrors the TUI's ToolTerminalWidget.

import { useState } from 'react'
import * as Collapsible from '@radix-ui/react-collapsible'

interface ToolTerminalProps {
  name: string
  target: string
  stdout: string
  status: 'running' | 'success' | 'error'
}

function statusIcon(status: string): string {
  if (status === 'success') return '✓'
  if (status === 'error') return '✗'
  return '⚙'
}

function statusColorClass(status: string): string {
  if (status === 'success') return 'text-success'
  if (status === 'error') return 'text-danger'
  return 'text-primary animate-pulse-subtle'
}

function borderColorClass(status: string): string {
  if (status === 'success') return 'border-success/30'
  if (status === 'error') return 'border-danger/30'
  return 'border-primary/30'
}

export default function ToolTerminal({ name, target, stdout, status }: ToolTerminalProps) {
  const [open, setOpen] = useState(status === 'running')

  // Truncate long target strings for display
  const displayTarget = target.length > 60 ? '…' + target.slice(-57) : target

  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className="animate-fade-in">
      <Collapsible.Trigger asChild>
        <button className={`flex items-center gap-2 w-full px-3 py-1.5 text-left
                          hover:bg-surface-hover/50 transition-colors duration-150 rounded group`}>
          <span className="text-[10px] text-dim transition-transform duration-200"
                style={{ transform: open ? 'rotate(90deg)' : 'rotate(0deg)' }}>
            ▶
          </span>
          <span className={`text-[10px] ${statusColorClass(status)}`}>
            {statusIcon(status)}
          </span>
          <span className="text-[10px] font-mono text-primary-dim tracking-wide">
            {name}
          </span>
          {displayTarget && (
            <span className="text-[10px] text-dim truncate max-w-[300px]">
              {displayTarget}
            </span>
          )}
        </button>
      </Collapsible.Trigger>

      <Collapsible.Content className="overflow-hidden data-[state=open]:animate-fade-in">
        <div className={`mx-3 mb-2 rounded bg-surface border-l-2 ${borderColorClass(status)} overflow-hidden`}>
          <pre className="text-xs font-mono text-dim leading-relaxed whitespace-pre-wrap break-words
                        p-3 max-h-[400px] overflow-y-auto">
            {stdout || (status === 'running' ? '…' : '(no output)')}
          </pre>
        </div>
      </Collapsible.Content>
    </Collapsible.Root>
  )
}

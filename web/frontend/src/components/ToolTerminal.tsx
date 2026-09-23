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

  const isNewFile =
    (name === 'write_file' && target.toLowerCase().includes('new !')) ||
    stdout.startsWith('[SYSTEM SUCCESS: NEW FILE') ||
    stdout.startsWith('[NEW FILE')

  // Clean target to strip trailing " new !" for base display
  const cleanTarget = target.replace(/\s+new\s*!$/i, '')
  const displayTarget = cleanTarget.length > 50 ? '…' + cleanTarget.slice(-47) : cleanTarget

  // Strip system message header so pure content is displayed in green
  const contentToDisplay = isNewFile
    ? stdout
        .replace(/^\[SYSTEM SUCCESS: NEW FILE[^\]]*\]\s*/i, '')
        .replace(/^\[NEW FILE[^\]]*\]\s*/i, '')
    : stdout

  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className="animate-fade-in">
      <Collapsible.Trigger asChild>
        <button
          className={`flex items-center gap-2 w-full px-3 py-1.5 text-left
                     hover:bg-surface-hover/50 transition-colors duration-150 rounded group`}
        >
          <span
            className="text-[10px] text-dim transition-transform duration-200"
            style={{ transform: open ? 'rotate(90deg)' : 'rotate(0deg)' }}
          >
            ▶
          </span>
          <span className={`text-[10px] ${statusColorClass(status)}`}>
            {statusIcon(status)}
          </span>
          <span className="text-[10px] font-mono text-primary-dim tracking-wide">
            {name}
          </span>
          {displayTarget && (
            <span className="text-[10px] text-dim truncate max-w-[280px]">
              {displayTarget}
            </span>
          )}
          {isNewFile && (
            <span className="text-[10px] font-mono font-bold px-1.5 py-0.5 rounded bg-success/20 text-success border border-success/30">
              new !
            </span>
          )}
        </button>
      </Collapsible.Trigger>

      <Collapsible.Content className="overflow-hidden data-[state=open]:animate-fade-in">
        <div
          className={`mx-3 mb-2 rounded bg-surface border-l-2 ${borderColorClass(status)} overflow-hidden`}
        >
          {isNewFile && status !== 'error' ? (
            <div className="p-3 max-h-[400px] overflow-y-auto bg-success/5 font-mono">
              <div className="flex items-center justify-between pb-2 mb-2 border-b border-success/20 text-[10px] text-success">
                <span className="font-semibold">📄 {cleanTarget} (New File)</span>
                <span className="text-dim text-[10px]">
                  {contentToDisplay ? contentToDisplay.split('\n').length : 0} lines
                </span>
              </div>
              <pre className="text-xs text-success leading-relaxed whitespace-pre-wrap break-words select-text font-mono">
                {contentToDisplay || (status === 'running' ? '…' : '(empty file)')}
              </pre>
            </div>
          ) : (
            <pre
              className="text-xs font-mono text-dim leading-relaxed whitespace-pre-wrap break-words
                          p-3 max-h-[400px] overflow-y-auto"
            >
              {stdout || (status === 'running' ? '…' : '(no output)')}
            </pre>
          )}
        </div>
      </Collapsible.Content>
    </Collapsible.Root>
  )
}

// Citrine Web UI — ThinkingBlock Component
// Collapsible thinking/reasoning panel using Radix Collapsible.
// Mirrors the TUI's ThinkingMessage widget.

import { useState, useEffect } from 'react'
import * as Collapsible from '@radix-ui/react-collapsible'
import { useAutoScroll } from '../hooks/useAutoScroll'

interface ThinkingBlockProps {
  title: string
  content: string
  finalized: boolean
  identity?: string
}

export default function ThinkingBlock({ title, content, finalized, identity }: ThinkingBlockProps) {
  const [open, setOpen] = useState(!finalized)
  const { containerRef: preRef, handleScroll } = useAutoScroll<HTMLPreElement>(content, {
    identity,
    enabled: open && Boolean(content.trim()),
    threshold: 35,
  })

  useEffect(() => {
    setOpen(!finalized)
  }, [identity, finalized])

  if (!content.trim()) return null

  const lineCount = content.split('\n').length

  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className="animate-fade-in">
      <Collapsible.Trigger asChild>
        <button className="flex items-center gap-2 w-full px-3 py-1.5 text-left
                         hover:bg-surface-hover/50 transition-colors duration-150 rounded group">
          <span className="text-[10px] text-dim transition-transform duration-200"
                style={{ transform: open ? 'rotate(90deg)' : 'rotate(0deg)' }}>
            ▶
          </span>
          <span className={`text-[10px] font-mono uppercase tracking-wider ${finalized ? 'text-dim' : 'text-thinking animate-pulse-subtle'}`}>
            {finalized ? `${title} (${lineCount} lines)` : `${title}…`}
          </span>
        </button>
      </Collapsible.Trigger>

      <Collapsible.Content className="overflow-hidden data-[state=open]:animate-fade-in">
        <div className="mx-3 mb-2 px-3 py-2 rounded bg-surface border-l-2 border-thinking/30">
          <pre
            ref={preRef}
            onScroll={handleScroll}
            className="text-xs text-dim font-mono leading-relaxed whitespace-pre-wrap break-words max-h-[300px] overflow-y-auto"
          >
            {content}
          </pre>
        </div>
      </Collapsible.Content>
    </Collapsible.Root>
  )
}

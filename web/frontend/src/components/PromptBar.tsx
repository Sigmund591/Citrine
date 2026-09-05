// Citrine Web UI — PromptBar Component
// Mirrors src/ui/widgets/history_input.py

import { useState, useRef, useCallback } from 'react'

interface PromptBarProps {
  onSubmit: (message: string) => void
  onAbort: () => void
  disabled: boolean
  agentBusy: boolean
}

export default function PromptBar({ onSubmit, onAbort, disabled, agentBusy }: PromptBarProps) {
  const [value, setValue] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  const handleSubmit = useCallback(() => {
    const trimmed = value.trim()
    if (!trimmed || disabled) return
    onSubmit(trimmed)
    setValue('')

    // Reset textarea height
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }
  }, [value, disabled, onSubmit])

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        handleSubmit()
      }
      // Escape to abort
      if (e.key === 'Escape' && agentBusy) {
        e.preventDefault()
        onAbort()
      }
    },
    [handleSubmit, onAbort, agentBusy],
  )

  const handleInput = useCallback((e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setValue(e.target.value)
    // Auto-resize
    const ta = e.target
    ta.style.height = 'auto'
    ta.style.height = Math.min(ta.scrollHeight, 200) + 'px'
  }, [])

  return (
    <div className="flex items-end gap-2 px-4 py-3 bg-surface border-t border-rule">
      <span className="text-primary font-bold text-lg pb-1 select-none">❯</span>
      <textarea
        ref={textareaRef}
        value={value}
        onChange={handleInput}
        onKeyDown={handleKeyDown}
        disabled={disabled}
        placeholder={disabled ? '' : 'Ask anything… (Shift+Enter for multiline)'}
        rows={1}
        className="flex-1 bg-transparent text-text placeholder-dim resize-none outline-none
                   text-sm leading-relaxed py-1.5 max-h-[200px] overflow-y-auto
                   disabled:opacity-40 disabled:cursor-not-allowed"
        autoFocus
      />
      {agentBusy ? (
        <button
          onClick={onAbort}
          className="px-3 py-1.5 rounded-md bg-danger/20 text-danger text-xs font-medium
                     hover:bg-danger/30 transition-colors duration-200 whitespace-nowrap"
        >
          ■ Stop
        </button>
      ) : (
        <button
          onClick={handleSubmit}
          disabled={disabled || !value.trim()}
          className="px-3 py-1.5 rounded-md bg-primary/20 text-primary text-xs font-medium
                     hover:bg-primary/30 transition-colors duration-200 whitespace-nowrap
                     disabled:opacity-30 disabled:cursor-not-allowed"
        >
          Send ↵
        </button>
      )}
    </div>
  )
}

import { useState, useRef, useCallback, useEffect, useImperativeHandle, forwardRef } from 'react'
import SlashHints from './SlashHints'
import type { SlashCommandDef } from '../types'

export interface PromptBarRef {
  setValue: (value: string) => void
  focus: () => void
}

interface PromptBarProps {
  onSubmit: (message: string) => void
  onAbort: () => void
  disabled: boolean
  agentBusy: boolean
  commands?: SlashCommandDef[]
}

const PromptBar = forwardRef<PromptBarRef, PromptBarProps>(function PromptBar(
  {
    onSubmit,
    onAbort,
    disabled,
    agentBusy,
    commands = [],
  }: PromptBarProps,
  ref,
) {
  const [value, setValue] = useState('')
  const [hintsVisible, setHintsVisible] = useState(false)
  const [selectedIndex, setSelectedIndex] = useState(0)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  useImperativeHandle(
    ref,
    () => ({
      setValue: (newValue: string) => {
        setValue(newValue)
        if (textareaRef.current) {
          textareaRef.current.focus()
          textareaRef.current.style.height = 'auto'
          textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`
        }
      },
      focus: () => {
        textareaRef.current?.focus()
      },
    }),
    [],
  )

  // Show/hide hints when typing starts with '/'
  useEffect(() => {
    if (value.startsWith('/') && value.length >= 1 && !value.includes(' ')) {
      setHintsVisible(true)
    } else {
      setHintsVisible(false)
    }
  }, [value])

  const filteredCommands = commands.filter((cmd) => {
    const q = value.slice(1).toLowerCase().trim()
    if (!q) return true
    if (cmd.name.toLowerCase().startsWith(q)) return true
    return cmd.aliases.some((alias) => alias.toLowerCase().startsWith(q))
  })

  const handleSelectCommand = useCallback((cmdName: string) => {
    setValue(`${cmdName} `)
    setHintsVisible(false)
    if (textareaRef.current) {
      textareaRef.current.focus()
    }
  }, [])

  const handleSubmit = useCallback(() => {
    const trimmed = value.trim()
    if (!trimmed || disabled) return
    onSubmit(trimmed)
    setValue('')
    setHintsVisible(false)

    // Reset textarea height
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }
  }, [value, disabled, onSubmit])

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
      if (hintsVisible && filteredCommands.length > 0) {
        if (e.key === 'ArrowDown') {
          e.preventDefault()
          setSelectedIndex((prev) => (prev + 1) % filteredCommands.length)
          return
        }
        if (e.key === 'ArrowUp') {
          e.preventDefault()
          setSelectedIndex((prev) => (prev - 1 + filteredCommands.length) % filteredCommands.length)
          return
        }
        if (e.key === 'Tab') {
          e.preventDefault()
          const chosen = filteredCommands[selectedIndex % filteredCommands.length]
          if (chosen) {
            handleSelectCommand(`/${chosen.name}`)
          }
          return
        }
        if (e.key === 'Enter' && !e.shiftKey) {
          // If query is an incomplete command, complete it first
          const currentQuery = value.slice(1).toLowerCase().trim()
          const matched = filteredCommands[selectedIndex % filteredCommands.length]
          if (matched && matched.name !== currentQuery) {
            e.preventDefault()
            handleSelectCommand(`/${matched.name}`)
            return
          }
        }
        if (e.key === 'Escape') {
          e.preventDefault()
          setHintsVisible(false)
          return
        }
      }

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
    [hintsVisible, filteredCommands, selectedIndex, value, handleSelectCommand, handleSubmit, agentBusy, onAbort],
  )

  const handleInput = useCallback((e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setValue(e.target.value)
    setSelectedIndex(0)
    // Auto-resize
    const ta = e.target
    ta.style.height = 'auto'
    ta.style.height = Math.min(ta.scrollHeight, 200) + 'px'
  }, [])

  return (
    <div className="relative flex items-end gap-2 px-4 py-3 bg-surface border-t border-rule focus-within:border-accent">
      {/* Floating slash hints popover */}
      <SlashHints
        input={value}
        commands={commands}
        selectedIndex={selectedIndex}
        visible={hintsVisible}
        onSelect={handleSelectCommand}
      />

      <span className="text-primary font-bold text-lg pb-1 select-none font-mono">❯</span>
      <textarea
        ref={textareaRef}
        value={value}
        onChange={handleInput}
        onKeyDown={handleKeyDown}
        disabled={disabled}
        placeholder={disabled ? '' : 'Ask anything or type / for commands… (Shift+Enter for multiline)'}
        rows={1}
        className="flex-1 bg-transparent text-text placeholder-dim resize-none outline-none
                   text-sm leading-relaxed py-1.5 max-h-[200px] overflow-y-auto
                   disabled:opacity-40 disabled:cursor-not-allowed"
        autoFocus
      />
      {agentBusy ? (
        <button
          type="button"
          onClick={onAbort}
          className="px-3 py-1.5 rounded-md bg-danger/20 text-danger text-xs font-medium
                     hover:bg-danger/30 transition-colors duration-200 whitespace-nowrap"
        >
          ■ Stop
        </button>
      ) : (
        <button
          type="button"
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
})

export default PromptBar

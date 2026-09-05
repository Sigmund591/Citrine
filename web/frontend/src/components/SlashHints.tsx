// Citrine Web UI — Slash Command Autocomplete Popover
// Floating dropdown showing matching slash commands as the user types.

import type { SlashCommandDef } from '../types'

interface SlashHintsProps {
  input: string
  commands: SlashCommandDef[]
  selectedIndex: number
  visible: boolean
  onSelect: (commandName: string) => void
}

const DEFAULT_COMMANDS: SlashCommandDef[] = [
  { name: 'agent', description: 'Switch to full agentic mode with tools', aliases: ['a'] },
  { name: 'chat', description: 'Switch to conversational mode without tools', aliases: [] },
  { name: 'plan', description: 'Switch to planning mode — produce a structured plan', aliases: ['p'] },
  { name: 'clear', description: 'Clear timeline & turn counter', aliases: ['c', 'cls'] },
  { name: 'sidebar', description: 'Toggle sessions sidebar', aliases: ['sb'] },
  { name: 'help', description: 'Show available slash commands', aliases: ['h', '?'] },
]

export default function SlashHints({
  input,
  commands,
  selectedIndex,
  visible,
  onSelect,
}: SlashHintsProps) {
  if (!visible || !input.startsWith('/')) {
    return null
  }

  const query = input.slice(1).toLowerCase().trim()
  const activeCommands = commands.length > 0 ? commands : DEFAULT_COMMANDS

  const matches = activeCommands.filter((cmd) => {
    if (!query) return true
    if (cmd.name.toLowerCase().startsWith(query)) return true
    return cmd.aliases.some((alias) => alias.toLowerCase().startsWith(query))
  })

  if (matches.length === 0) {
    return null
  }

  const clampedIndex = Math.max(0, Math.min(selectedIndex, matches.length - 1))

  return (
    <div className="absolute bottom-full left-0 right-0 mb-2 max-h-64 overflow-y-auto rounded-lg border border-rule/80 bg-surface/95 p-1.5 shadow-2xl backdrop-blur-md z-40 animate-slide-up">
      <div className="flex items-center justify-between px-2.5 py-1 text-[11px] font-mono tracking-wider text-dim border-b border-rule-subtle/50 mb-1">
        <span>COMMAND SUGGESTIONS</span>
        <span className="text-[10px] text-dim/80">↑↓ navigate · Tab/Enter complete · Esc close</span>
      </div>

      <div className="space-y-0.5">
        {matches.map((cmd, idx) => {
          const isSelected = idx === clampedIndex
          return (
            <button
              key={cmd.name}
              type="button"
              onMouseDown={(e) => {
                e.preventDefault()
                onSelect(`/${cmd.name}`)
              }}
              className={`w-full flex items-center justify-between px-3 py-2 rounded-md text-left transition-colors font-mono text-xs ${
                isSelected
                  ? 'bg-surface-hover text-text-bright border-l-2 border-primary pl-2.5'
                  : 'text-text hover:bg-surface-hover/60'
              }`}
            >
              <div className="flex items-center space-x-2">
                <span className="font-semibold text-primary">/{cmd.name}</span>
                {cmd.aliases.length > 0 && (
                  <span className="text-[11px] text-dim">
                    ({cmd.aliases.map((a) => `/${a}`).join(', ')})
                  </span>
                )}
              </div>
              <span className="text-[11px] text-dim truncate max-w-[260px] sm:max-w-[400px]">
                {cmd.description}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}

// Citrine Web UI — Command Palette Component
// Modal dialog triggered by Ctrl+K or Ctrl+P (mirrors Textual Command Palette in src/tui/command_provider.py).

import { useState, useEffect, useRef, useMemo, type KeyboardEvent } from 'react'
import type { SlashCommandDef } from '../types'
import { THEME_LIST, applyTheme } from '../themes'
import { useModelsCache } from '../hooks/useModelsCache'

interface PaletteItem {
  id: string
  label: string
  description?: string
  shortcut?: string
  category: 'Commands' | 'Actions'
  action: () => void
}

interface CommandPaletteProps {
  isOpen: boolean
  onClose: () => void
  commands: SlashCommandDef[]
  onRunCommand: (command: string) => void
  onNewSession: () => void
  onToggleSidebar: () => void
  onToggleInspector?: () => void
  onSelectModel?: (modelName: string, backend?: string, reasoningEffort?: string) => void
}

export default function CommandPalette({
  isOpen,
  onClose,
  commands,
  onRunCommand,
  onNewSession,
  onToggleSidebar,
  onToggleInspector,
  onSelectModel,
}: CommandPaletteProps) {
  const [query, setQuery] = useState('')
  const [selectedIndex, setSelectedIndex] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const { models } = useModelsCache({ enabled: isOpen })

  useEffect(() => {
    if (isOpen) {
      setQuery('')
      setSelectedIndex(0)
      setTimeout(() => inputRef.current?.focus(), 50)
    }
  }, [isOpen])

  const items: PaletteItem[] = useMemo(() => {
    const list: PaletteItem[] = [
      {
        id: 'new_session',
        label: 'New Session',
        description: 'Start a fresh conversation',
        shortcut: 'Ctrl+N',
        category: 'Actions',
        action: () => {
          onNewSession()
          onClose()
        },
      },
      {
        id: 'toggle_sidebar',
        label: 'Toggle Sessions Sidebar',
        description: 'Show or hide past sessions panel',
        shortcut: 'Ctrl+B',
        category: 'Actions',
        action: () => {
          onToggleSidebar()
          onClose()
        },
      },
      ...(onToggleInspector
        ? [
            {
              id: 'toggle_inspector',
              label: 'Toggle Agent Inspector',
              description: 'Show or hide agent state and memory panel',
              shortcut: 'Ctrl+I',
              category: 'Actions' as const,
              action: () => {
                onToggleInspector()
                onClose()
              },
            },
          ]
        : []),
      {
        id: 'mode_agent',
        label: 'Switch to Mode: Agent',
        description: 'Full autonomous agentic execution with tools',
        category: 'Actions',
        action: () => {
          onRunCommand('/agent')
          onClose()
        },
      },
      {
        id: 'mode_chat',
        label: 'Switch to Mode: Chat',
        description: 'Conversational response without tool execution',
        category: 'Actions',
        action: () => {
          onRunCommand('/chat')
          onClose()
        },
      },
      {
        id: 'mode_plan',
        label: 'Switch to Mode: Plan',
        description: 'Produce a structured plan before taking action',
        category: 'Actions',
        action: () => {
          onRunCommand('/plan')
          onClose()
        },
      },
      {
        id: 'clear_timeline',
        label: 'Clear Cognitive Timeline',
        description: 'Clear current chat history and reset turn counter',
        category: 'Actions',
        action: () => {
          onRunCommand('/clear')
          onClose()
        },
      },
      // Theme switching actions
      ...THEME_LIST.map((theme) => ({
        id: `theme_${theme.id}`,
        label: `Theme: ${theme.name}`,
        description: theme.tagline,
        category: 'Actions' as const,
        action: () => {
          applyTheme(theme.id)
          onClose()
        },
      })),
    ]

    // Add registered slash commands
    for (const cmd of commands) {
      list.push({
        id: `cmd_${cmd.name}`,
        label: `/${cmd.name}`,
        description: cmd.description,
        shortcut: cmd.aliases.length > 0 ? `/${cmd.aliases[0]}` : undefined,
        category: 'Commands',
        action: () => {
          onRunCommand(`/${cmd.name}`)
          onClose()
        },
      })
    }

    // Add model switching actions from hoisted models cache
    if (onSelectModel) {
      for (const m of models) {
        const descParts = [m.family || m.backend, m.size, m.quantization].filter(Boolean)
        list.push({
          id: `model_${m.backend || 'ollama'}_${m.name}`,
          label: `Switch Model: ${m.name}`,
          description: descParts.length > 0 ? descParts.join(' • ') : 'Model',
          category: 'Actions',
          action: () => {
            onSelectModel(m.name, m.backend)
            onClose()
          },
        })
      }
    }

    return list
  }, [commands, onNewSession, onToggleSidebar, onToggleInspector, onRunCommand, onClose, onSelectModel, models])

  const filteredItems = useMemo(() => {
    const q = query.toLowerCase().trim()
    if (!q) return items
    return items.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        (item.description && item.description.toLowerCase().includes(q)),
    )
  }, [items, query])

  const handleKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setSelectedIndex((prev) => (prev + 1) % Math.max(1, filteredItems.length))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setSelectedIndex((prev) => (prev - 1 + filteredItems.length) % Math.max(1, filteredItems.length))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const item = filteredItems[selectedIndex]
      if (item) {
        item.action()
      }
    } else if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
    }
  }

  if (!isOpen) return null

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-20 bg-black/60 backdrop-blur-xs p-4 animate-fade-in"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl bg-surface border border-rule/80 rounded-xl shadow-2xl overflow-hidden flex flex-col max-h-[70vh] animate-slide-up"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={handleKeyDown}
      >
        {/* Search Bar */}
        <div className="flex items-center px-4 py-3 border-b border-rule/60 focus-within:border-accent gap-3">
          <span className="text-primary font-bold text-base font-mono">❯</span>
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setSelectedIndex(0)
            }}
            placeholder="Type a command or search action… (Esc to exit)"
            className="flex-1 bg-transparent text-text-bright placeholder-dim outline-none text-sm font-sans"
          />
          <kbd className="hidden sm:inline-block px-1.5 py-0.5 text-[10px] font-mono text-dim bg-bg rounded border border-rule-subtle">
            ESC
          </kbd>
        </div>

        {/* Results List */}
        <div className="flex-1 overflow-y-auto p-2 divide-y divide-rule-subtle/30">
          {filteredItems.length === 0 ? (
            <div className="py-8 text-center text-xs text-dim">No matching commands or actions</div>
          ) : (
            filteredItems.map((item, idx) => {
              const isSelected = idx === selectedIndex
              return (
                <div
                  key={item.id}
                  onClick={item.action}
                  onMouseEnter={() => setSelectedIndex(idx)}
                  className={`flex items-center justify-between px-3 py-2.5 rounded-lg cursor-pointer transition-colors text-xs ${
                    isSelected
                      ? 'bg-surface-hover text-text-bright border-l-2 border-primary pl-2.5'
                      : 'text-text hover:bg-surface-hover/60'
                  }`}
                >
                  <div className="flex flex-col">
                    <span className="font-medium">{item.label}</span>
                    {item.description && (
                      <span className="text-[11px] text-dim">{item.description}</span>
                    )}
                  </div>

                  <div className="flex items-center space-x-2">
                    {item.shortcut && (
                      <kbd className="px-1.5 py-0.5 text-[10px] font-mono text-dim bg-bg rounded border border-rule-subtle">
                        {item.shortcut}
                      </kbd>
                    )}
                    <span className="text-[10px] text-dim/60 uppercase tracking-wider font-mono">
                      {item.category}
                    </span>
                  </div>
                </div>
              )
            })
          )}
        </div>

        {/* Footer */}
        <div className="px-4 py-2 bg-bg/50 border-t border-rule/40 text-[11px] font-mono text-dim flex items-center justify-between">
          <span>↑↓ to navigate</span>
          <span>↵ to execute</span>
        </div>
      </div>
    </div>
  )
}

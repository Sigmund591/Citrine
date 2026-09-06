// Citrine Web UI — ModelSelector Component
// Dropdown menu populated by pulled local Ollama models.
// Positioned in the StatusBar above the PromptBar.

import { useState, useEffect, useRef, useCallback } from 'react'
import type { ModelInfo } from '../types'

interface ModelSelectorProps {
  currentModel: string
  onSelectModel: (modelName: string) => void
  disabled?: boolean
}

export default function ModelSelector({
  currentModel,
  onSelectModel,
  disabled = false,
}: ModelSelectorProps) {
  const [isOpen, setIsOpen] = useState(false)
  const [models, setModels] = useState<ModelInfo[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const containerRef = useRef<HTMLDivElement>(null)

  const fetchModels = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await fetch('/api/models')
      if (res.ok) {
        const data = await res.json()
        setModels(data.models || [])
      } else {
        setError('Failed to load models')
      }
    } catch {
      setError('Ollama unavailable')
    } finally {
      setLoading(false)
    }
  }, [])

  // Fetch models on mount
  useEffect(() => {
    fetchModels()
  }, [fetchModels])

  // Close when clicking outside
  useEffect(() => {
    if (!isOpen) return
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false)
      }
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  const handleToggle = () => {
    if (disabled) return
    if (!isOpen) {
      fetchModels()
    }
    setIsOpen((prev) => !prev)
  }

  const handleSelect = (modelName: string) => {
    onSelectModel(modelName)
    setIsOpen(false)
  }

  return (
    <div ref={containerRef} className="relative inline-block text-left select-none">
      {/* Trigger Button */}
      <button
        type="button"
        onClick={handleToggle}
        disabled={disabled}
        title={disabled ? 'Agent busy' : 'Select local model'}
        className={`flex items-center gap-1.5 px-2 py-0.5 rounded transition-all duration-150 border ${
          isOpen
            ? 'bg-surface-hover border-accent/60 text-accent-bright shadow-xs'
            : disabled
            ? 'border-transparent text-dim/60 cursor-not-allowed'
            : 'border-rule/40 hover:border-rule text-dim hover:text-text-bright hover:bg-surface-hover/80 cursor-pointer'
        }`}
      >
        <span className="text-[11px] text-accent/80 font-bold">λ</span>
        <span className="truncate max-w-[180px] sm:max-w-[240px] font-medium text-xs">
          {currentModel || 'Select Model'}
        </span>
        <span
          className={`text-[9px] text-dim transition-transform duration-200 ${
            isOpen ? '-rotate-180 text-accent' : ''
          }`}
        >
          ▾
        </span>
      </button>

      {/* Popover Dropdown (Opens upward above the status bar) */}
      {isOpen && (
        <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-72 sm:w-80 bg-surface-elevated/95 backdrop-blur-md rounded-lg border border-rule shadow-2xl z-50 overflow-hidden animate-in fade-in zoom-in-95 duration-100">
          {/* Header */}
          <div className="flex items-center justify-between px-3 py-2 border-b border-rule/70 bg-bg/50 text-[11px] font-mono">
            <span className="text-text-bright font-bold flex items-center gap-1.5">
              <span className="text-accent">◆</span> Local Models
            </span>
            <div className="flex items-center gap-2">
              <span className="text-dim text-[10px] bg-surface px-1.5 py-0.5 rounded border border-rule-subtle">
                {models.length} pulled
              </span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  fetchModels()
                }}
                title="Refresh models"
                className="text-dim hover:text-text-bright transition-colors p-0.5"
              >
                ↻
              </button>
            </div>
          </div>

          {/* List of Models */}
          <div className="max-h-60 overflow-y-auto p-1 font-mono text-xs divide-y divide-rule/20">
            {loading && models.length === 0 ? (
              <div className="py-6 text-center text-dim text-xs">
                <span className="inline-block animate-spin mr-1.5">◴</span>
                Querying Ollama…
              </div>
            ) : error ? (
              <div className="py-4 px-3 text-center text-danger text-[11px]">
                {error}
                <button
                  type="button"
                  onClick={fetchModels}
                  className="block mx-auto mt-1.5 text-accent hover:underline text-[10px]"
                >
                  Retry
                </button>
              </div>
            ) : models.length === 0 ? (
              <div className="py-6 text-center text-dim text-xs">
                No pulled models found in Ollama.
              </div>
            ) : (
              models.map((m) => {
                const isSelected =
                  m.name === currentModel ||
                  m.name.replace(/:latest$/, '') === currentModel.replace(/:latest$/, '')

                return (
                  <button
                    key={m.name}
                    type="button"
                    onClick={() => handleSelect(m.name)}
                    className={`w-full flex items-center justify-between px-2.5 py-2 rounded text-left transition-colors ${
                      isSelected
                        ? 'bg-accent/15 text-accent-bright font-semibold'
                        : 'hover:bg-surface-hover/80 text-text hover:text-text-bright'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0 pr-2">
                      <span
                        className={`text-xs select-none ${
                          isSelected ? 'text-accent' : 'text-dim/40'
                        }`}
                      >
                        {isSelected ? '✓' : '○'}
                      </span>
                      <div className="truncate">
                        <div className="truncate text-xs font-mono">{m.name}</div>
                        {m.family && (
                          <div className="text-[10px] text-dim/80 flex items-center gap-1.5">
                            <span>{m.family}</span>
                            {m.quantization && <span>• {m.quantization}</span>}
                          </div>
                        )}
                      </div>
                    </div>

                    {m.size && (
                      <span className="shrink-0 text-[10px] px-1.5 py-0.5 rounded bg-surface border border-rule-subtle text-dim font-mono">
                        {m.size}
                      </span>
                    )}
                  </button>
                )
              })
            )}
          </div>
        </div>
      )}
    </div>
  )
}

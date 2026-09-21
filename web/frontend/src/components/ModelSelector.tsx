// Citrine Web UI — ModelSelector Component
// Dual provider selector + model selector:
// 1. Provider selector chooses the active backend (OpenRouter, Gemini, OpenAI, Ollama, etc.)
// 2. Model selector strictly displays models belonging to the selected backend.

import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import type { ModelInfo } from '../types'

interface ModelSelectorProps {
  currentModel: string
  currentBackend?: string
  onSelectModel: (modelName: string, backend?: string) => void
  disabled?: boolean
}

const BACKEND_METADATA: Record<string, { label: string; icon: string; badgeColor: string }> = {
  ollama: { label: 'Local (Ollama)', icon: '◆', badgeColor: 'text-accent border-accent/30' },
  openrouter: { label: 'OpenRouter', icon: '⚡', badgeColor: 'text-warning border-warning/30' },
  gemini: { label: 'Gemini', icon: '✦', badgeColor: 'text-primary border-primary/30' },
  openai: { label: 'OpenAI', icon: '◈', badgeColor: 'text-success border-success/30' },
  llamacpp: { label: 'llama.cpp', icon: '▲', badgeColor: 'text-dim border-rule-subtle' },
}

export default function ModelSelector({
  currentModel,
  currentBackend,
  onSelectModel,
  disabled = false,
}: ModelSelectorProps) {
  const [isProviderOpen, setIsProviderOpen] = useState(false)
  const [isModelOpen, setIsModelOpen] = useState(false)
  const [models, setModels] = useState<ModelInfo[]>([])
  const [selectedBackend, setSelectedBackend] = useState<string>(currentBackend || 'ollama')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const containerRef = useRef<HTMLDivElement>(null)

  // Keep selectedBackend in sync with incoming currentBackend prop
  useEffect(() => {
    if (currentBackend) {
      setSelectedBackend(currentBackend.toLowerCase())
    }
  }, [currentBackend])

  const fetchModels = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await fetch('/api/models')
      if (res.ok) {
        const data = await res.json()
        const fetchedModels: ModelInfo[] = data.models || []
        setModels(fetchedModels)

        // If backend isn't explicitly set yet, determine from response or active model
        if (!currentBackend) {
          if (data.active_backend) {
            setSelectedBackend(data.active_backend.toLowerCase())
          } else if (currentModel) {
            const found = fetchedModels.find(
              (m) =>
                m.name === currentModel ||
                m.name.replace(/:latest$/, '') === currentModel.replace(/:latest$/, '')
            )
            if (found && found.backend) {
              setSelectedBackend(found.backend.toLowerCase())
            }
          }
        }
      } else {
        setError('Failed to load models')
      }
    } catch {
      setError('Model registry unavailable')
    } finally {
      setLoading(false)
    }
  }, [currentBackend, currentModel])

  // Fetch models on mount
  useEffect(() => {
    fetchModels()
  }, [fetchModels])

  // Close when clicking outside or pressing Escape
  useEffect(() => {
    if (!isProviderOpen && !isModelOpen) return
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsProviderOpen(false)
        setIsModelOpen(false)
      }
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsProviderOpen(false)
        setIsModelOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isProviderOpen, isModelOpen])

  const handleToggleProvider = () => {
    if (disabled) return
    if (!isProviderOpen) {
      fetchModels()
      setIsModelOpen(false)
    }
    setIsProviderOpen((prev) => !prev)
  }

  const handleToggleModel = () => {
    if (disabled) return
    if (!isModelOpen) {
      fetchModels()
      setIsProviderOpen(false)
    }
    setIsModelOpen((prev) => !prev)
  }

  // Group models by backend
  const grouped = useMemo(() => {
    const map: Record<string, ModelInfo[]> = {}
    for (const m of models) {
      const b = (m.backend || 'ollama').toLowerCase()
      if (!map[b]) map[b] = []
      map[b].push(m)
    }
    return map
  }, [models])

  // Order backends logically: openrouter -> gemini -> openai -> ollama -> llamacpp -> others
  const backendKeys = useMemo(() => {
    const priority = ['openrouter', 'gemini', 'openai', 'ollama', 'llamacpp']
    const keys = Object.keys(grouped)
    return keys.sort((a, b) => {
      const idxA = priority.indexOf(a)
      const idxB = priority.indexOf(b)
      if (idxA !== -1 && idxB !== -1) return idxA - idxB
      if (idxA !== -1) return -1
      if (idxB !== -1) return 1
      return a.localeCompare(b)
    })
  }, [grouped])

  // Current provider metadata
  const currentProviderMeta = useMemo(() => {
    const key = (selectedBackend || 'ollama').toLowerCase()
    return (
      BACKEND_METADATA[key] || {
        label: key.charAt(0).toUpperCase() + key.slice(1),
        icon: '◆',
        badgeColor: 'text-dim border-rule-subtle',
      }
    )
  }, [selectedBackend])

  // Models strictly for the selected backend
  const modelsForSelectedBackend = useMemo(() => {
    const b = (selectedBackend || 'ollama').toLowerCase()
    return grouped[b] || []
  }, [grouped, selectedBackend])

  const handleSelectProvider = (backendKey: string) => {
    const normKey = backendKey.toLowerCase()
    setSelectedBackend(normKey)
    setIsProviderOpen(false)

    // If current model is not part of this backend, auto-select first model
    const backendModels = grouped[normKey] || []
    const currentInBackend = backendModels.some(
      (m) =>
        m.name === currentModel ||
        m.name.replace(/:latest$/, '') === currentModel.replace(/:latest$/, '')
    )

    if (!currentInBackend && backendModels.length > 0) {
      const nextModel = backendModels[0].name
      onSelectModel(nextModel, normKey)
    } else if (normKey !== (currentBackend || '').toLowerCase()) {
      onSelectModel(currentModel, normKey)
    }
  }

  const handleSelectModel = (modelName: string, backend?: string) => {
    const targetBackend = backend || selectedBackend
    onSelectModel(modelName, targetBackend)
    setIsModelOpen(false)
  }

  return (
    <div ref={containerRef} className="relative inline-flex items-center gap-1.5 text-left select-none font-mono text-xs">
      {/* ── 1. Provider Trigger Button ── */}
      <div className="relative">
        <button
          type="button"
          onClick={handleToggleProvider}
          disabled={disabled}
          title={disabled ? 'Agent busy' : 'Select backend provider'}
          className={`flex items-center gap-1.5 px-2 py-0.5 rounded transition-all duration-150 border ${
            isProviderOpen
              ? 'bg-surface-hover border-accent/60 text-accent-bright shadow-xs'
              : disabled
              ? 'border-transparent text-dim/60 cursor-not-allowed'
              : 'border-rule/40 hover:border-rule text-dim hover:text-text-bright hover:bg-surface-hover/80 cursor-pointer'
          }`}
        >
          <span className="text-accent/90">{currentProviderMeta.icon}</span>
          <span className="font-medium truncate max-w-[110px] sm:max-w-[130px]">
            {currentProviderMeta.label}
          </span>
          <span
            className={`text-[9px] text-dim transition-transform duration-200 ${
              isProviderOpen ? '-rotate-180 text-accent' : ''
            }`}
          >
            ▾
          </span>
        </button>

        {/* Provider Popover (Opens upward above status bar) */}
        {isProviderOpen && (
          <div className="absolute bottom-full left-0 mb-2 w-64 bg-surface-elevated/95 backdrop-blur-md rounded-lg border border-rule shadow-2xl z-50 overflow-hidden animate-in fade-in zoom-in-95 duration-100">
            {/* Header */}
            <div className="flex items-center justify-between px-3 py-2 border-b border-rule/70 bg-bg/50 text-[11px] font-mono">
              <span className="text-text-bright font-bold flex items-center gap-1.5">
                <span className="text-accent">◆</span> Providers
              </span>
              <span className="text-dim text-[10px] bg-surface px-1.5 py-0.5 rounded border border-rule-subtle">
                {backendKeys.length} configured
              </span>
            </div>

            {/* Provider List */}
            <div className="max-h-64 overflow-y-auto p-1 font-mono text-xs space-y-0.5">
              {backendKeys.length === 0 ? (
                <div className="py-4 px-3 text-center text-dim text-xs">
                  No providers configured.
                </div>
              ) : (
                backendKeys.map((b) => {
                  const meta = BACKEND_METADATA[b] || {
                    label: b.toUpperCase(),
                    icon: '◆',
                    badgeColor: 'text-dim border-rule-subtle',
                  }
                  const count = (grouped[b] || []).length
                  const isSelected = b.toLowerCase() === selectedBackend.toLowerCase()

                  return (
                    <button
                      key={b}
                      type="button"
                      onClick={() => handleSelectProvider(b)}
                      className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded text-left transition-colors cursor-pointer ${
                        isSelected
                          ? 'bg-accent/15 text-accent-bright font-semibold'
                          : 'hover:bg-surface-hover/80 text-text hover:text-text-bright'
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0 pr-2">
                        <span className={`text-xs select-none ${isSelected ? 'text-accent' : 'text-dim/40'}`}>
                          {isSelected ? '✓' : '○'}
                        </span>
                        <span className="text-accent/90 shrink-0">{meta.icon}</span>
                        <span className="truncate text-xs font-mono">{meta.label}</span>
                      </div>
                      <span className="shrink-0 text-[10px] px-1.5 py-0.5 rounded bg-surface border border-rule-subtle text-dim font-mono">
                        {count} {count === 1 ? 'model' : 'models'}
                      </span>
                    </button>
                  )
                })
              )}
            </div>
          </div>
        )}
      </div>

      <span className="text-rule/60 text-[11px] select-none">/</span>

      {/* ── 2. Model Trigger Button ── */}
      <div className="relative">
        <button
          type="button"
          onClick={handleToggleModel}
          disabled={disabled}
          title={disabled ? 'Agent busy' : `Select model for ${currentProviderMeta.label}`}
          className={`flex items-center gap-1.5 px-2 py-0.5 rounded transition-all duration-150 border ${
            isModelOpen
              ? 'bg-surface-hover border-accent/60 text-accent-bright shadow-xs'
              : disabled
              ? 'border-transparent text-dim/60 cursor-not-allowed'
              : 'border-rule/40 hover:border-rule text-dim hover:text-text-bright hover:bg-surface-hover/80 cursor-pointer'
          }`}
        >
          <span className="text-[11px] text-accent/80 font-bold">λ</span>
          <span className="truncate max-w-[150px] sm:max-w-[200px] font-medium">
            {currentModel || 'Select Model'}
          </span>
          <span
            className={`text-[9px] text-dim transition-transform duration-200 ${
              isModelOpen ? '-rotate-180 text-accent' : ''
            }`}
          >
            ▾
          </span>
        </button>

        {/* Model Popover (Opens upward above status bar, strictly showing selected provider's models) */}
        {isModelOpen && (
          <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-72 sm:w-84 bg-surface-elevated/95 backdrop-blur-md rounded-lg border border-rule shadow-2xl z-50 overflow-hidden animate-in fade-in zoom-in-95 duration-100">
            {/* Header */}
            <div className="flex items-center justify-between px-3 py-2 border-b border-rule/70 bg-bg/50 text-[11px] font-mono">
              <span className="text-text-bright font-bold flex items-center gap-1.5 truncate">
                <span className="text-accent">{currentProviderMeta.icon}</span>
                <span className="truncate">{currentProviderMeta.label} Models</span>
              </span>
              <div className="flex items-center gap-2 shrink-0">
                <span className="text-dim text-[10px] bg-surface px-1.5 py-0.5 rounded border border-rule-subtle">
                  {modelsForSelectedBackend.length} available
                </span>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    fetchModels()
                  }}
                  title="Refresh models"
                  className="text-dim hover:text-text-bright transition-colors p-0.5 cursor-pointer"
                >
                  ↻
                </button>
              </div>
            </div>

            {/* Model List (Filtered strictly to selected provider) */}
            <div className="max-h-72 overflow-y-auto p-1 font-mono text-xs space-y-0.5">
              {loading && models.length === 0 ? (
                <div className="py-6 text-center text-dim text-xs">
                  <span className="inline-block animate-spin mr-1.5">◴</span>
                  Loading models…
                </div>
              ) : error ? (
                <div className="py-4 px-3 text-center text-danger text-[11px]">
                  {error}
                  <button
                    type="button"
                    onClick={fetchModels}
                    className="block mx-auto mt-1.5 text-accent hover:underline text-[10px] cursor-pointer"
                  >
                    Retry
                  </button>
                </div>
              ) : modelsForSelectedBackend.length === 0 ? (
                <div className="py-6 px-3 text-center text-dim text-xs">
                  No models found for {currentProviderMeta.label}.
                </div>
              ) : (
                modelsForSelectedBackend.map((m) => {
                  const isSelected =
                    m.name === currentModel ||
                    m.name.replace(/:latest$/, '') === currentModel.replace(/:latest$/, '')

                  return (
                    <button
                      key={`${selectedBackend}:${m.name}`}
                      type="button"
                      onClick={() => handleSelectModel(m.name, m.backend || selectedBackend)}
                      className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded text-left transition-colors cursor-pointer ${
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
                          {m.family && m.family !== selectedBackend && (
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
    </div>
  )
}

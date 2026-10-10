// Citrine Web UI — ModelSelector Component
// Dual provider selector + model selector with per-model reasoning & dynamic catalog support:
// 1. Provider selector chooses the active backend (OpenRouter, Gemini, OpenAI, Ollama, etc.)
// 2. Model selector filters models belonging to the selected backend with instant search.
// 3. Reasoning controls adapt dynamically to the selected model's reasoning capabilities.

import { useState, useEffect, useRef, useMemo } from 'react'
import type { ModelInfo } from '../types'
import { useModelsCache } from '../hooks/useModelsCache'

interface ModelSelectorProps {
  currentModel: string
  currentBackend?: string
  currentReasoningEffort?: string
  onSelectModel: (modelName: string, backend?: string, reasoningEffort?: string) => void
  disabled?: boolean
}

const BACKEND_METADATA: Record<string, { label: string; icon: string; badgeColor: string }> = {
  ollama: { label: 'Local (Ollama)', icon: '◆', badgeColor: 'text-accent border-accent/30' },
  openrouter: { label: 'OpenRouter', icon: '⚡', badgeColor: 'text-warning border-warning/30' },
  gemini: { label: 'Gemini', icon: '✦', badgeColor: 'text-primary border-primary/30' },
  openai: { label: 'OpenAI', icon: '◈', badgeColor: 'text-success border-success/30' },
  llamacpp: { label: 'llama.cpp', icon: '▲', badgeColor: 'text-dim border-rule-subtle' },
}

function isSameModel(a: string, b: string): boolean {
  if (a === b) return true
  const normA = a.toLowerCase().replace(/^openrouter\//, '').replace(/:latest$/, '')
  const normB = b.toLowerCase().replace(/^openrouter\//, '').replace(/:latest$/, '')
  return normA === normB
}

function defaultEffortFor(model?: ModelInfo): string | undefined {
  if (!model?.reasoning) return undefined
  return model.reasoning.default_effort || (model.reasoning.supported ? 'medium' : undefined)
}

export default function ModelSelector({
  currentModel,
  currentBackend,
  currentReasoningEffort,
  onSelectModel,
  disabled = false,
}: ModelSelectorProps) {
  const [isProviderOpen, setIsProviderOpen] = useState(false)
  const [isModelOpen, setIsModelOpen] = useState(false)
  const [isReasoningOpen, setIsReasoningOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [isRefreshing, setIsRefreshing] = useState(false)

  const containerRef = useRef<HTMLDivElement>(null)
  const searchInputRef = useRef<HTMLInputElement>(null)

  const {
    models,
    activeBackend: cachedActiveBackend,
    reasoningEffort: cachedReasoningEffort,
    loading,
    error,
    refetch,
  } = useModelsCache()

  // Derive the active backend directly from currentBackend prop, matching model, or cache
  const activeBackend = useMemo(() => {
    if (currentBackend) {
      return currentBackend.toLowerCase()
    }
    if (currentModel) {
      const found = models.find((m) => isSameModel(m.name, currentModel))
      if (found?.backend) {
        return found.backend.toLowerCase()
      }
    }
    if (cachedActiveBackend) {
      return cachedActiveBackend.toLowerCase()
    }
    return 'ollama'
  }, [currentBackend, currentModel, models, cachedActiveBackend])

  // Current selected model metadata
  const selectedModelMeta = useMemo(() => {
    return models.find((m) => isSameModel(m.name, currentModel))
  }, [models, currentModel])

  const reasoningInfo = selectedModelMeta?.reasoning
  const isReasoningSupported = Boolean(reasoningInfo?.supported ?? reasoningInfo != null)
  const isReasoningMandatory = Boolean(reasoningInfo?.mandatory)

  const availableEfforts = useMemo(() => {
    const rawEfforts =
      reasoningInfo?.supported_efforts && reasoningInfo.supported_efforts.length > 0
        ? reasoningInfo.supported_efforts
        : (isReasoningMandatory ? [] : ['none', 'low', 'medium', 'high', 'max'])

    if (isReasoningMandatory) {
      return rawEfforts.filter((e) => e.toLowerCase() !== 'none')
    }
    const withoutNone = rawEfforts.filter((e) => e.toLowerCase() !== 'none')
    return ['none', ...withoutNone]
  }, [reasoningInfo, isReasoningMandatory])

  const canTuneEffort = useMemo(() => {
    if (!isReasoningSupported) return false
    if (isReasoningMandatory) {
      return availableEfforts.length > 1
    }
    return true
  }, [isReasoningSupported, isReasoningMandatory, availableEfforts])

  const effectiveEffort = useMemo(() => {
    let effort: string | undefined
    if (currentReasoningEffort) {
      effort = currentReasoningEffort.toLowerCase()
    } else if (cachedReasoningEffort) {
      effort = cachedReasoningEffort.toLowerCase()
    } else {
      const def = defaultEffortFor(selectedModelMeta)
      if (def) {
        effort = def.toLowerCase()
      } else {
        effort = isReasoningSupported ? 'medium' : 'none'
      }
    }

    if (isReasoningMandatory && effort === 'none') {
      const def = defaultEffortFor(selectedModelMeta)
      if (def && def.toLowerCase() !== 'none') {
        effort = def.toLowerCase()
      } else if (availableEfforts.length > 0) {
        effort = availableEfforts[0].toLowerCase()
      } else {
        effort = 'medium'
      }
    }

    return effort || (isReasoningSupported ? 'medium' : 'none')
  }, [
    currentReasoningEffort,
    cachedReasoningEffort,
    selectedModelMeta,
    isReasoningSupported,
    isReasoningMandatory,
    availableEfforts,
  ])

  // Close dropdowns on outside click or Escape
  useEffect(() => {
    if (!isProviderOpen && !isModelOpen && !isReasoningOpen) return
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsProviderOpen(false)
        setIsModelOpen(false)
        setIsReasoningOpen(false)
      }
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsProviderOpen(false)
        setIsModelOpen(false)
        setIsReasoningOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isProviderOpen, isModelOpen, isReasoningOpen])

  // Auto-focus search input when model picker opens
  useEffect(() => {
    if (isModelOpen) {
      setTimeout(() => {
        searchInputRef.current?.focus()
      }, 50)
    } else {
      setSearchQuery('')
    }
  }, [isModelOpen])

  const handleToggleProvider = () => {
    if (disabled) return
    setIsModelOpen(false)
    setIsReasoningOpen(false)
    setIsProviderOpen((prev) => !prev)
  }

  const handleToggleModel = () => {
    if (disabled) return
    setIsProviderOpen(false)
    setIsReasoningOpen(false)
    setIsModelOpen((prev) => !prev)
  }

  const handleToggleReasoning = () => {
    if (disabled || !canTuneEffort) return
    setIsProviderOpen(false)
    setIsModelOpen(false)
    setIsReasoningOpen((prev) => !prev)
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
    const key = activeBackend
    return (
      BACKEND_METADATA[key] || {
        label: key.charAt(0).toUpperCase() + key.slice(1),
        icon: '◆',
        badgeColor: 'text-dim border-rule-subtle',
      }
    )
  }, [activeBackend])

  // Filtered models for current backend
  const filteredModels = useMemo(() => {
    let list = grouped[activeBackend] || []
    if (activeBackend === 'openrouter') {
      list = [...list].sort((a, b) =>
        a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
      )
    }
    if (!searchQuery.trim()) return list
    const q = searchQuery.toLowerCase().trim()
    return list.filter((m) =>
      m.name.toLowerCase().includes(q) ||
      (m.label && m.label.toLowerCase().includes(q)) ||
      (m.family && m.family.toLowerCase().includes(q))
    )
  }, [grouped, activeBackend, searchQuery])

  const handleSelectProvider = (backendKey: string) => {
    const normKey = backendKey.toLowerCase()
    setIsProviderOpen(false)

    const backendModels = grouped[normKey] || []
    const currentInBackend = backendModels.some((m) => isSameModel(m.name, currentModel))

    if (!currentInBackend && backendModels.length > 0) {
      const nextModel = backendModels[0].name
      const defaultEffort = defaultEffortFor(backendModels[0])
      if (defaultEffort !== undefined) {
        onSelectModel(nextModel, normKey, defaultEffort)
      } else {
        onSelectModel(nextModel, normKey)
      }
    } else if (normKey !== activeBackend) {
      if (effectiveEffort && effectiveEffort !== 'none') {
        onSelectModel(currentModel, normKey, effectiveEffort)
      } else {
        onSelectModel(currentModel, normKey)
      }
    }
  }

  const handleSelectModel = (modelName: string, backend?: string) => {
    const targetBackend = backend || activeBackend
    const found = models.find((m) => m.name === modelName)
    const defaultEffort = defaultEffortFor(found)
    if (defaultEffort !== undefined) {
      onSelectModel(modelName, targetBackend, defaultEffort)
    } else {
      onSelectModel(modelName, targetBackend)
    }
    setIsModelOpen(false)
    setSearchQuery('')
  }

  const handleSelectEffort = (effort: string) => {
    setIsReasoningOpen(false)
    onSelectModel(currentModel, activeBackend, effort)
  }

  const handleForceRefresh = async (e: React.MouseEvent) => {
    e.stopPropagation()
    setIsRefreshing(true)
    try {
      await fetch('/api/models/refresh', { method: 'POST' })
    } catch {
      // Ignore network errors on refresh endpoint
    } finally {
      await refetch()
      setIsRefreshing(false)
    }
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

        {/* Provider Popover */}
        {isProviderOpen && (
          <div className="absolute bottom-full left-0 mb-2 w-64 bg-surface-elevated/95 backdrop-blur-md rounded-lg border border-rule shadow-2xl z-50 overflow-hidden animate-in fade-in zoom-in-95 duration-100">
            <div className="flex items-center justify-between px-3 py-2 border-b border-rule/70 bg-bg/50 text-[11px] font-mono">
              <span className="text-text-bright font-bold flex items-center gap-1.5">
                <span className="text-accent">◆</span> Providers
              </span>
              <span className="text-dim text-[10px] bg-surface px-1.5 py-0.5 rounded border border-rule-subtle">
                {backendKeys.length} configured
              </span>
            </div>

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
                  const isSelected = b.toLowerCase() === activeBackend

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
            {selectedModelMeta?.label || currentModel || 'Select Model'}
          </span>
          <span
            className={`text-[9px] text-dim transition-transform duration-200 ${
              isModelOpen ? '-rotate-180 text-accent' : ''
            }`}
          >
            ▾
          </span>
        </button>

        {/* Model Popover */}
        {isModelOpen && (
          <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-80 sm:w-96 bg-surface-elevated/95 backdrop-blur-md rounded-lg border border-rule shadow-2xl z-50 overflow-hidden animate-in fade-in zoom-in-95 duration-100">
            {/* Header */}
            <div className="flex items-center justify-between px-3 py-2 border-b border-rule/70 bg-bg/50 text-[11px] font-mono">
              <span className="text-text-bright font-bold flex items-center gap-1.5 truncate">
                <span className="text-accent">{currentProviderMeta.icon}</span>
                <span className="truncate">{currentProviderMeta.label} Models</span>
              </span>
              <div className="flex items-center gap-2 shrink-0">
                <span className="text-dim text-[10px] bg-surface px-1.5 py-0.5 rounded border border-rule-subtle">
                  {filteredModels.length} of {(grouped[activeBackend] || []).length}
                </span>
                <button
                  type="button"
                  onClick={handleForceRefresh}
                  disabled={isRefreshing}
                  title="Force refresh model list"
                  className={`text-dim hover:text-text-bright transition-colors p-0.5 cursor-pointer ${
                    isRefreshing ? 'animate-spin text-accent' : ''
                  }`}
                >
                  ↻
                </button>
              </div>
            </div>

            {/* Instant Filter Search Bar */}
            <div className="p-1.5 border-b border-rule/50 bg-bg/30">
              <input
                ref={searchInputRef}
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter models (e.g. claude, gpt, deepseek)..."
                className="w-full px-2.5 py-1 bg-surface border border-rule-subtle rounded text-xs text-text placeholder:text-dim/60 focus:outline-none focus:border-accent font-mono"
              />
            </div>

            {/* Model List */}
            <div className="max-h-72 overflow-y-auto p-1 font-mono text-xs space-y-0.5">
              {loading && models.length === 0 ? (
                <div className="py-6 text-center text-dim text-xs">
                  <span className="inline-block animate-spin mr-1.5">◴</span>
                  Loading models…
                </div>
              ) : error ? (
                <div className="py-4 px-3 text-center text-danger text-[11px]">
                  {error.message || 'Model registry unavailable'}
                  <button
                    type="button"
                    onClick={() => refetch()}
                    className="block mx-auto mt-1.5 text-accent hover:underline text-[10px] cursor-pointer"
                  >
                    Retry
                  </button>
                </div>
              ) : filteredModels.length === 0 ? (
                <div className="py-6 px-3 text-center text-dim text-xs">
                  {searchQuery ? `No models matching "${searchQuery}"` : `No models found for ${currentProviderMeta.label}.`}
                </div>
              ) : (
                filteredModels.map((m) => {
                  const isSelected =
                    m.name === currentModel ||
                    m.name.replace(/:latest$/, '') === currentModel.replace(/:latest$/, '')

                  return (
                    <button
                      key={`${activeBackend}:${m.name}`}
                      type="button"
                      onClick={() => handleSelectModel(m.name, m.backend || activeBackend)}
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
                        <div className="truncate min-w-0">
                          <div className="truncate text-xs font-mono font-medium">
                            {m.label || m.name}
                          </div>
                          {m.label && m.label !== m.name && (
                            <div className="text-[10px] text-dim/70 truncate font-mono">
                              {m.name}
                            </div>
                          )}
                          <div className="text-[10px] text-dim/80 flex items-center gap-1.5 mt-0.5">
                            {m.family && m.family !== activeBackend && (
                              <span>{m.family}</span>
                            )}
                            {m.reasoning?.supported && (
                              <span className="text-warning flex items-center gap-0.5 font-semibold">
                                ⚡ {m.reasoning.mandatory ? 'always-on' : 'reasoning'}
                              </span>
                            )}
                            {m.supports_tools === false && (
                              <span className="text-danger/80">no-tools</span>
                            )}
                          </div>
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

      {/* ── 3. Reasoning / Thinking Selector ── */}
      {isReasoningSupported && (
        <>
          <span className="text-rule/60 text-[11px] select-none">/</span>
          <div className="relative">
            {!canTuneEffort ? (
              <span
                title="Reasoning is mandatory for this model with fixed compute"
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-warning/30 bg-warning/10 text-warning text-[10px] font-medium"
              >
                <span>⚡</span>
                <span>Always-on</span>
              </span>
            ) : (
              <>
                <button
                  type="button"
                  onClick={handleToggleReasoning}
                  disabled={disabled}
                  title={
                    isReasoningMandatory
                      ? 'Reasoning is mandatory for this model (select effort level)'
                      : 'Configure model reasoning / thinking effort'
                  }
                  className={`flex items-center gap-1 px-1.5 py-0.5 rounded transition-all duration-150 border text-[10px] ${
                    isReasoningOpen
                      ? 'bg-warning/20 border-warning text-warning shadow-xs'
                      : effectiveEffort === 'none'
                      ? 'border-rule/40 text-dim hover:text-text hover:bg-surface-hover/80 cursor-pointer'
                      : 'border-warning/30 hover:border-warning/60 bg-warning/10 text-warning cursor-pointer font-semibold'
                  }`}
                >
                  <span>⚡</span>
                  <span className="uppercase tracking-wider">
                    {effectiveEffort === 'none' ? 'Off' : effectiveEffort}
                  </span>
                  <span
                    className={`text-[8px] transition-transform duration-200 ${
                      isReasoningOpen ? '-rotate-180 text-warning' : ''
                    }`}
                  >
                    ▾
                  </span>
                </button>

                {isReasoningOpen && (
                  <div className="absolute bottom-full right-0 mb-2 w-36 bg-surface-elevated/95 backdrop-blur-md rounded-lg border border-rule shadow-2xl z-50 overflow-hidden animate-in fade-in zoom-in-95 duration-100 font-mono text-xs p-1">
                    <div className="px-2 py-1 text-[10px] text-dim border-b border-rule/50 mb-0.5 font-bold uppercase tracking-wider flex items-center justify-between">
                      <span>Reasoning Effort</span>
                      {isReasoningMandatory && (
                        <span className="text-[9px] text-warning/80 lowercase">(always-on)</span>
                      )}
                    </div>
                    {availableEfforts.map((effort) => {
                      const isSelected = effectiveEffort === effort.toLowerCase()
                      const label = effort === 'none' ? 'Off (Disabled)' : effort.charAt(0).toUpperCase() + effort.slice(1)
                      return (
                        <button
                          key={effort}
                          type="button"
                          onClick={() => handleSelectEffort(effort)}
                          className={`w-full flex items-center justify-between px-2 py-1 rounded text-left transition-colors cursor-pointer text-xs ${
                            isSelected
                              ? 'bg-warning/20 text-warning font-semibold'
                              : 'hover:bg-surface-hover text-text hover:text-text-bright'
                          }`}
                        >
                          <span>{label}</span>
                          {isSelected && <span className="text-warning">✓</span>}
                        </button>
                      )
                    })}
                  </div>
                )}
              </>
            )}
          </div>
        </>
      )}
    </div>
  )
}

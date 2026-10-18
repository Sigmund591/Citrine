// Citrine Web UI — Unified Model Registry Cache Hook
// Manages deduplicated, shared queries for the model registry.
// Hoists model caching to avoid duplicate network calls between ModelSelector and CommandPalette.

import { useCallback } from 'react'
import type { ModelInfo } from '../types'
import { createResourceCache, type BaseResourceSnapshot } from './createResourceCache'

export interface ModelsCacheSnapshot extends BaseResourceSnapshot {
  models: ModelInfo[]
  activeBackend: string | null
  currentModel: string | null
  reasoningEffort: string | null
}

const modelsCache = createResourceCache<ModelsCacheSnapshot, ModelInfo[]>({
  initialSnapshot: {
    models: [],
    activeBackend: null,
    currentModel: null,
    reasoningEffort: null,
    loading: false,
    error: null,
    isStale: true,
  },
  shouldSkipFetch: (snapshot, force) => !force && !snapshot.isStale && snapshot.models.length > 0,
  request: async (signal) => {
    const res = await fetch('/api/models', { signal })
    if (!res.ok) throw new Error(`Failed to load models: ${res.status}`)
    return res.json()
  },
  onSuccess: (data: any, prev) => ({
    ...prev,
    models: Array.isArray(data.models) ? data.models : [],
    activeBackend: data.active_backend || null,
    currentModel: data.current_model || null,
    reasoningEffort: data.reasoning_effort || null,
    loading: false,
    error: null,
    isStale: false,
  }),
  getResult: (snapshot) => snapshot.models,
})

export const fetchModels = (force = false) => modelsCache.fetch(force)
export const invalidateModelsCache = (options?: { force?: boolean }) => modelsCache.invalidate(options)
export const _resetModelsCache = () => modelsCache.reset()

export interface UseModelsCacheOptions {
  enabled?: boolean
}

export function useModelsCache({ enabled = true }: UseModelsCacheOptions = {}) {
  const snapshot = modelsCache.useResource({ enabled })

  const refetch = useCallback(() => modelsCache.fetch(true), [])
  const invalidate = useCallback((options?: { force?: boolean }) => modelsCache.invalidate(options), [])

  return {
    models: snapshot.models,
    activeBackend: snapshot.activeBackend,
    currentModel: snapshot.currentModel,
    reasoningEffort: snapshot.reasoningEffort,
    loading: snapshot.loading,
    error: snapshot.error,
    isStale: snapshot.isStale,
    refetch,
    invalidate,
  }
}

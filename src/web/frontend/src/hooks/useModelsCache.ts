// Citrine Web UI — Unified Model Registry Cache Hook
// Manages deduplicated, shared queries for the model registry.
// Hoists model caching to avoid duplicate network calls between ModelSelector and CommandPalette.

import { useSyncExternalStore, useEffect, useCallback } from 'react'
import type { ModelInfo } from '../types'

export interface ModelsCacheSnapshot {
  models: ModelInfo[]
  activeBackend: string | null
  currentModel: string | null
  reasoningEffort: string | null
  loading: boolean
  error: Error | null
  isStale: boolean
}

let currentSnapshot: ModelsCacheSnapshot = {
  models: [],
  activeBackend: null,
  currentModel: null,
  reasoningEffort: null,
  loading: false,
  error: null,
  isStale: true,
}

const listeners = new Set<() => void>()
let activeConsumersCount = 0
let currentGeneration = 0
let inFlightController: AbortController | null = null
let inFlightPromise: Promise<ModelInfo[]> | null = null

function notifyListeners(): void {
  for (const listener of listeners) {
    listener()
  }
}

function subscribe(callback: () => void): () => void {
  listeners.add(callback)
  return () => {
    listeners.delete(callback)
  }
}

function getSnapshot(): ModelsCacheSnapshot {
  return currentSnapshot
}

export function fetchModels(force = false): Promise<ModelInfo[]> {
  // If not forced and data is already cached and valid, return cached models immediately
  if (!force && !currentSnapshot.isStale && currentSnapshot.models.length > 0) {
    return Promise.resolve(currentSnapshot.models)
  }

  // If already fetching and not a forced refresh, return the existing in-flight promise
  if (inFlightPromise && !force) {
    return inFlightPromise
  }

  // If forcing a fresh request, abort any previous in-flight controller
  if (inFlightController) {
    inFlightController.abort()
    inFlightController = null
  }

  currentGeneration += 1
  const generation = currentGeneration
  const controller = new AbortController()
  inFlightController = controller

  currentSnapshot = {
    ...currentSnapshot,
    loading: true,
  }
  notifyListeners()

  const promise = (async () => {
    try {
      const res = await fetch('/api/models', { signal: controller.signal })
      if (!res.ok) throw new Error(`Failed to load models: ${res.status}`)
      const data = await res.json()

      // Drop stale responses if a newer generation started
      if (generation !== currentGeneration) {
        return currentSnapshot.models
      }

      currentSnapshot = {
        models: Array.isArray(data.models) ? data.models : [],
        activeBackend: data.active_backend || null,
        currentModel: data.current_model || null,
        reasoningEffort: data.reasoning_effort || null,
        loading: false,
        error: null,
        isStale: false,
      }
      notifyListeners()
      return currentSnapshot.models
    } catch (err: unknown) {
      if (generation === currentGeneration) {
        const isAborted = controller.signal.aborted
        currentSnapshot = {
          ...currentSnapshot,
          loading: false,
          error: isAborted ? null : (err instanceof Error ? err : new Error(String(err))),
        }
        notifyListeners()
      }
      return currentSnapshot.models
    } finally {
      if (generation === currentGeneration) {
        inFlightController = null
        inFlightPromise = null
      }
    }
  })()

  inFlightPromise = promise
  return promise
}

export function invalidateModelsCache(options?: { force?: boolean }): Promise<ModelInfo[]> {
  currentSnapshot = {
    ...currentSnapshot,
    isStale: true,
  }
  notifyListeners()
  if (options?.force || activeConsumersCount > 0) {
    return fetchModels(true)
  }
  return Promise.resolve(currentSnapshot.models)
}

function registerActiveConsumer(): void {
  activeConsumersCount += 1
}

function unregisterActiveConsumer(): void {
  activeConsumersCount = Math.max(0, activeConsumersCount - 1)
  if (activeConsumersCount === 0 && inFlightController) {
    inFlightController.abort()
    inFlightController = null
    inFlightPromise = null
    if (currentSnapshot.loading) {
      currentSnapshot = {
        ...currentSnapshot,
        loading: false,
      }
      notifyListeners()
    }
  }
}

export function _resetModelsCache(): void {
  if (inFlightController) {
    inFlightController.abort()
    inFlightController = null
  }
  inFlightPromise = null
  currentGeneration = 0
  activeConsumersCount = 0
  currentSnapshot = {
    models: [],
    activeBackend: null,
    currentModel: null,
    reasoningEffort: null,
    loading: false,
    error: null,
    isStale: true,
  }
  notifyListeners()
}

export interface UseModelsCacheOptions {
  enabled?: boolean
}

export function useModelsCache({ enabled = true }: UseModelsCacheOptions = {}) {
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)

  useEffect(() => {
    if (!enabled) return

    registerActiveConsumer()
    void fetchModels(false)

    return () => {
      unregisterActiveConsumer()
    }
  }, [enabled])

  const refetch = useCallback(() => fetchModels(true), [])
  const invalidate = useCallback(() => invalidateModelsCache(), [])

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

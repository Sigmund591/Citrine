// Purpose: Single source of truth for query deduplication, consumer refcounting, generation tracking,
//          and AbortController lifecycle across shared resource hooks in Citrine Web UI.
//          Centralizes external store subscriptions and background fetch cancellation across resource hooks.

import { useSyncExternalStore, useEffect } from 'react'

export interface BaseResourceSnapshot {
  loading: boolean
  error: Error | null
  isStale: boolean
}

export interface ResourceCacheConfig<TSnapshot extends BaseResourceSnapshot, TResult, TRaw = unknown> {
  initialSnapshot: TSnapshot
  request: (signal: AbortSignal) => Promise<TRaw>
  onSuccess: (data: TRaw, prev: TSnapshot) => TSnapshot
  getResult: (snapshot: TSnapshot) => TResult
  shouldSkipFetch?: (snapshot: TSnapshot, force: boolean) => boolean
}

export interface ResourceCache<TSnapshot extends BaseResourceSnapshot, TResult> {
  subscribe: (callback: () => void) => () => void
  getSnapshot: () => TSnapshot
  fetch: (force?: boolean) => Promise<TResult>
  invalidate: (options?: { force?: boolean }) => Promise<TResult>
  mutate: (updater: (prev: TSnapshot) => TSnapshot) => void
  reset: () => void
  useResource: (options?: { enabled?: boolean }) => TSnapshot
}

export function createResourceCache<TSnapshot extends BaseResourceSnapshot, TResult, TRaw = unknown>(
  config: ResourceCacheConfig<TSnapshot, TResult, TRaw>,
): ResourceCache<TSnapshot, TResult> {
  let currentSnapshot: TSnapshot = { ...config.initialSnapshot }
  const listeners = new Set<() => void>()
  let activeConsumersCount = 0
  let currentGeneration = 0
  let inFlightController: AbortController | null = null
  let inFlightPromise: Promise<TResult> | null = null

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

  function getSnapshot(): TSnapshot {
    return currentSnapshot
  }

  function fetchResource(force = false): Promise<TResult> {
    if (config.shouldSkipFetch && config.shouldSkipFetch(currentSnapshot, force)) {
      return Promise.resolve(config.getResult(currentSnapshot))
    }

    if (inFlightPromise && !force) {
      return inFlightPromise
    }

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
        const rawData = await config.request(controller.signal)

        if (generation !== currentGeneration) {
          return config.getResult(currentSnapshot)
        }

        currentSnapshot = config.onSuccess(rawData, currentSnapshot)
        notifyListeners()
        return config.getResult(currentSnapshot)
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
        return config.getResult(currentSnapshot)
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

  function invalidate(options?: { force?: boolean }): Promise<TResult> {
    currentSnapshot = {
      ...currentSnapshot,
      isStale: true,
    }
    notifyListeners()
    if (options?.force || activeConsumersCount > 0) {
      return fetchResource(true)
    }
    return Promise.resolve(config.getResult(currentSnapshot))
  }

  function mutate(updater: (prev: TSnapshot) => TSnapshot): void {
    currentSnapshot = updater(currentSnapshot)
    notifyListeners()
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

  function reset(): void {
    if (inFlightController) {
      inFlightController.abort()
      inFlightController = null
    }
    inFlightPromise = null
    currentGeneration = 0
    activeConsumersCount = 0
    currentSnapshot = { ...config.initialSnapshot }
    notifyListeners()
  }

  function useResource({ enabled = true }: { enabled?: boolean } = {}): TSnapshot {
    const snapshot = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)

    useEffect(() => {
      if (!enabled) return

      registerActiveConsumer()
      void fetchResource(false)

      return () => {
        unregisterActiveConsumer()
      }
    }, [enabled])

    return snapshot
  }

  return {
    subscribe,
    getSnapshot,
    fetch: fetchResource,
    invalidate,
    mutate,
    reset,
    useResource,
  }
}

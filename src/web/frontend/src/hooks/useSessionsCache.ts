// Citrine Web UI — Unified Session List Cache Hook
// Manages deduplicated, event-invalidated queries for the sessions list.
// Replaces ad-hoc component polling loops with single-source-of-truth cache.

import { useSyncExternalStore, useEffect, useCallback } from 'react'
import type { SessionItemInfo } from '../types'

export interface SessionsCacheSnapshot {
  sessions: SessionItemInfo[]
  loading: boolean
  error: Error | null
  isStale: boolean
}

let currentSnapshot: SessionsCacheSnapshot = {
  sessions: [],
  loading: false,
  error: null,
  isStale: true,
}

const listeners = new Set<() => void>()
let activeConsumersCount = 0
let currentGeneration = 0
let inFlightController: AbortController | null = null
let inFlightPromise: Promise<SessionItemInfo[]> | null = null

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

function getSnapshot(): SessionsCacheSnapshot {
  return currentSnapshot
}

export function fetchSessions(force = false): Promise<SessionItemInfo[]> {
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
      const res = await fetch('/api/sessions', { signal: controller.signal })
      if (!res.ok) throw new Error(`Failed to fetch sessions: ${res.status}`)
      const data = await res.json()

      // Drop stale responses if a newer generation started
      if (generation !== currentGeneration) {
        return currentSnapshot.sessions
      }

      currentSnapshot = {
        sessions: Array.isArray(data.sessions) ? data.sessions : [],
        loading: false,
        error: null,
        isStale: false,
      }
      notifyListeners()
      return currentSnapshot.sessions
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
      return currentSnapshot.sessions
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

export function invalidateSessionsCache(options?: { force?: boolean }): Promise<SessionItemInfo[]> {
  currentSnapshot = {
    ...currentSnapshot,
    isStale: true,
  }
  notifyListeners()
  if (options?.force || activeConsumersCount > 0) {
    return fetchSessions(true)
  }
  return Promise.resolve(currentSnapshot.sessions)
}

export function mutateSessionsCache(updater: (prev: SessionItemInfo[]) => SessionItemInfo[]): void {
  currentSnapshot = {
    ...currentSnapshot,
    sessions: updater(currentSnapshot.sessions),
  }
  notifyListeners()
}

export async function deleteSession(id: string): Promise<boolean> {
  const previous = currentSnapshot.sessions
  mutateSessionsCache((sessions) => sessions.filter((s) => s.id !== id))
  try {
    const res = await fetch(`/api/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' })
    if (!res.ok) {
      mutateSessionsCache(() => previous)
      return false
    }
    await invalidateSessionsCache({ force: true })
    return true
  } catch (err) {
    mutateSessionsCache(() => previous)
    throw err
  }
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

export function _resetSessionsCache(): void {
  if (inFlightController) {
    inFlightController.abort()
    inFlightController = null
  }
  inFlightPromise = null
  currentGeneration = 0
  activeConsumersCount = 0
  currentSnapshot = {
    sessions: [],
    loading: false,
    error: null,
    isStale: true,
  }
  notifyListeners()
}

export interface UseSessionsCacheOptions {
  enabled?: boolean
}

export function useSessionsCache({ enabled = true }: UseSessionsCacheOptions = {}) {
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)

  useEffect(() => {
    if (!enabled) return

    registerActiveConsumer()
    void fetchSessions(false)

    return () => {
      unregisterActiveConsumer()
    }
  }, [enabled])

  const refetch = useCallback(() => fetchSessions(true), [])
  const invalidate = useCallback(() => invalidateSessionsCache(), [])
  const removeSession = useCallback((id: string) => deleteSession(id), [])
  const mutate = useCallback((updater: (prev: SessionItemInfo[]) => SessionItemInfo[]) => mutateSessionsCache(updater), [])

  return {
    sessions: snapshot.sessions,
    loading: snapshot.loading,
    error: snapshot.error,
    isStale: snapshot.isStale,
    refetch,
    invalidate,
    deleteSession: removeSession,
    mutate,
  }
}

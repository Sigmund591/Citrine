// Citrine Web UI — Unified Session List Cache Hook
// Manages deduplicated, event-invalidated queries for the sessions list.
// Replaces ad-hoc component polling loops with single-source-of-truth cache.

import { useCallback } from 'react'
import type { SessionItemInfo } from '../types'
import { createResourceCache, type BaseResourceSnapshot } from './createResourceCache'

export interface SessionsCacheSnapshot extends BaseResourceSnapshot {
  sessions: SessionItemInfo[]
}

const sessionsCache = createResourceCache<SessionsCacheSnapshot, SessionItemInfo[], SessionItemInfo[]>({
  initialSnapshot: {
    sessions: [],
    loading: false,
    error: null,
    isStale: true,
  },
  request: async (signal) => {
    const res = await fetch('/api/sessions', { signal })
    if (!res.ok) throw new Error(`Failed to fetch sessions: ${res.status}`)
    const data = await res.json()
    return Array.isArray(data.sessions) ? data.sessions : []
  },
  onSuccess: (sessions, prev) => ({
    ...prev,
    sessions,
    loading: false,
    error: null,
    isStale: false,
  }),
  getResult: (snapshot) => snapshot.sessions,
})

export const fetchSessions = (force = false) => sessionsCache.fetch(force)
export const invalidateSessionsCache = (options?: { force?: boolean }) => sessionsCache.invalidate(options)

export function mutateSessionsCache(updater: (prev: SessionItemInfo[]) => SessionItemInfo[]): void {
  sessionsCache.mutate((prev) => ({
    ...prev,
    sessions: updater(prev.sessions),
  }))
}

export async function deleteSession(id: string): Promise<boolean> {
  const previous = sessionsCache.getSnapshot().sessions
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

export const _resetSessionsCache = () => sessionsCache.reset()

export interface UseSessionsCacheOptions {
  enabled?: boolean
}

export function useSessionsCache({ enabled = true }: UseSessionsCacheOptions = {}) {
  const snapshot = sessionsCache.useResource({ enabled })

  const refetch = useCallback(() => sessionsCache.fetch(true), [])
  const invalidate = useCallback((options?: { force?: boolean }) => sessionsCache.invalidate(options), [])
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

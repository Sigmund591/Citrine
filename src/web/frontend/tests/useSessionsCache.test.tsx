import { act, renderHook } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import {
  useSessionsCache,
  invalidateSessionsCache,
  deleteSession,
  _resetSessionsCache,
} from '@src/hooks/useSessionsCache'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const mockResponse = (sessions: Array<{ id: string; title: string }>) =>
  ({
    ok: true,
    json: async () => ({
      sessions: sessions.map((s) => ({
        id: s.id,
        title: s.title,
        relative_time: 'now',
        turn_count: 1,
        created_at: '2026-01-01T00:00:00Z',
      })),
    }),
  }) as Response

describe('useSessionsCache', () => {
  beforeEach(() => {
    _resetSessionsCache()
    vi.restoreAllMocks()
  })

  it('fetches sessions on mount when enabled and populates cache', async () => {
    const fetchMock = vi.fn().mockResolvedValue(mockResponse([{ id: 's1', title: 'Session 1' }]))
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useSessionsCache({ enabled: true }))
    expect(result.current.loading).toBe(true)

    await act(async () => {})
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(result.current.loading).toBe(false)
    expect(result.current.sessions).toHaveLength(1)
    expect(result.current.sessions[0].title).toBe('Session 1')
  })

  it('does not fetch sessions when enabled is false', async () => {
    const fetchMock = vi.fn().mockResolvedValue(mockResponse([]))
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useSessionsCache({ enabled: false }))
    await act(async () => {})

    expect(fetchMock).not.toHaveBeenCalled()
    expect(result.current.sessions).toEqual([])
  })

  it('deduplicates concurrent fetches across multiple consumers', async () => {
    const d = deferred<Response>()
    const fetchMock = vi.fn().mockReturnValue(d.promise)
    vi.stubGlobal('fetch', fetchMock)

    const h1 = renderHook(() => useSessionsCache({ enabled: true }))
    const h2 = renderHook(() => useSessionsCache({ enabled: true }))

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(h1.result.current.loading).toBe(true)
    expect(h2.result.current.loading).toBe(true)

    await act(async () => {
      d.resolve(mockResponse([{ id: 's1', title: 'Shared' }]))
    })

    expect(h1.result.current.sessions[0].title).toBe('Shared')
    expect(h2.result.current.sessions[0].title).toBe('Shared')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('invalidates cache and re-fetches when invalidateSessionsCache is called', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(mockResponse([{ id: 's1', title: 'Initial' }]))
      .mockResolvedValueOnce(mockResponse([{ id: 's1', title: 'Updated' }]))
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useSessionsCache({ enabled: true }))
    await act(async () => {})
    expect(result.current.sessions[0].title).toBe('Initial')

    await act(async () => {
      await invalidateSessionsCache()
    })

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(result.current.sessions[0].title).toBe('Updated')
  })

  it('drops out-of-order stale responses', async () => {
    const oldReq = deferred<Response>()
    const newReq = deferred<Response>()

    const fetchMock = vi
      .fn()
      .mockReturnValueOnce(oldReq.promise)
      .mockReturnValueOnce(newReq.promise)
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useSessionsCache({ enabled: true }))

    // Trigger fresh invalidation before first request resolves
    await act(async () => {
      void invalidateSessionsCache({ force: true })
    })

    // Resolve newer request first
    await act(async () => {
      newReq.resolve(mockResponse([{ id: 's2', title: 'Newer' }]))
    })
    expect(result.current.sessions[0].title).toBe('Newer')

    // Resolve old request afterwards — must be ignored!
    await act(async () => {
      oldReq.resolve(mockResponse([{ id: 's1', title: 'Older' }]))
    })
    expect(result.current.sessions[0].title).toBe('Newer')
  })

  it('aborts in-flight request when all consumers unmount', () => {
    const fetchMock = vi.fn().mockReturnValue(new Promise(() => {}))
    vi.stubGlobal('fetch', fetchMock)

    const { unmount } = renderHook(() => useSessionsCache({ enabled: true }))
    const signal = fetchMock.mock.calls[0][1]?.signal as AbortSignal
    expect(signal.aborted).toBe(false)

    unmount()
    expect(signal.aborted).toBe(true)
  })

  it('optimistically removes session and confirms via server deletion', async () => {
    const fetchMock = vi.fn((_url: string, opts?: RequestInit) => {
      if (opts?.method === 'DELETE') {
        return Promise.resolve({ ok: true, json: async () => ({}) } as Response)
      }
      return Promise.resolve(mockResponse([{ id: 's1', title: 'Keep' }, { id: 's2', title: 'DeleteMe' }]))
    })
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useSessionsCache({ enabled: true }))
    await act(async () => {})
    expect(result.current.sessions).toHaveLength(2)

    await act(async () => {
      const ok = await deleteSession('s2')
      expect(ok).toBe(true)
    })

    expect(fetchMock).toHaveBeenCalledWith('/api/sessions/s2', { method: 'DELETE' })
  })

  it('reverts optimistic deletion if server delete fails', async () => {
    const fetchMock = vi.fn((_url: string, opts?: RequestInit) => {
      if (opts?.method === 'DELETE') {
        return Promise.resolve({ ok: false, status: 500 } as Response)
      }
      return Promise.resolve(mockResponse([{ id: 's1', title: 'Session 1' }]))
    })
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useSessionsCache({ enabled: true }))
    await act(async () => {})
    expect(result.current.sessions).toHaveLength(1)

    await act(async () => {
      const ok = await deleteSession('s1')
      expect(ok).toBe(false)
    })

    // Reverted back
    expect(result.current.sessions).toHaveLength(1)
    expect(result.current.sessions[0].id).toBe('s1')
  })
})

import { act, renderHook } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import {
  useModelsCache,
  invalidateModelsCache,
  _resetModelsCache,
  fetchModels,
} from '@src/hooks/useModelsCache'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const mockResponse = (models: Array<{ name: string; backend?: string; size?: string }>) =>
  ({
    ok: true,
    json: async () => ({
      models: models.map((m) => ({
        name: m.name,
        backend: m.backend || 'ollama',
        size: m.size || '7B',
        family: 'llama',
      })),
      active_backend: 'ollama',
      current_model: 'llama3:8b',
    }),
  }) as Response

describe('useModelsCache', () => {
  beforeEach(() => {
    _resetModelsCache()
    vi.restoreAllMocks()
  })

  it('fetches models on mount when enabled and populates cache', async () => {
    const fetchMock = vi.fn().mockResolvedValue(mockResponse([{ name: 'llama3:8b' }]))
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useModelsCache({ enabled: true }))
    expect(result.current.loading).toBe(true)

    await act(async () => {})
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(result.current.loading).toBe(false)
    expect(result.current.models).toHaveLength(1)
    expect(result.current.models[0].name).toBe('llama3:8b')
    expect(result.current.activeBackend).toBe('ollama')
  })

  it('does not fetch models when enabled is false', async () => {
    const fetchMock = vi.fn().mockResolvedValue(mockResponse([]))
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useModelsCache({ enabled: false }))
    await act(async () => {})

    expect(fetchMock).not.toHaveBeenCalled()
    expect(result.current.models).toEqual([])
  })

  it('deduplicates concurrent fetches across multiple consumers', async () => {
    const d = deferred<Response>()
    const fetchMock = vi.fn().mockReturnValue(d.promise)
    vi.stubGlobal('fetch', fetchMock)

    const h1 = renderHook(() => useModelsCache({ enabled: true }))
    const h2 = renderHook(() => useModelsCache({ enabled: true }))

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(h1.result.current.loading).toBe(true)
    expect(h2.result.current.loading).toBe(true)

    await act(async () => {
      d.resolve(mockResponse([{ name: 'shared-model' }]))
    })

    expect(h1.result.current.models[0].name).toBe('shared-model')
    expect(h2.result.current.models[0].name).toBe('shared-model')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('reuses valid cached models on subsequent consumer mount without duplicate network call', async () => {
    const fetchMock = vi.fn().mockResolvedValue(mockResponse([{ name: 'cached-model' }]))
    vi.stubGlobal('fetch', fetchMock)

    const h1 = renderHook(() => useModelsCache({ enabled: true }))
    await act(async () => {})
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(h1.result.current.models[0].name).toBe('cached-model')

    // Mount second consumer when cache is already populated and fresh
    const h2 = renderHook(() => useModelsCache({ enabled: true }))
    await act(async () => {})

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(h2.result.current.models[0].name).toBe('cached-model')
  })

  it('invalidates cache and re-fetches when invalidateModelsCache is called', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(mockResponse([{ name: 'initial' }]))
      .mockResolvedValueOnce(mockResponse([{ name: 'updated' }]))
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useModelsCache({ enabled: true }))
    await act(async () => {})
    expect(result.current.models[0].name).toBe('initial')

    await act(async () => {
      await invalidateModelsCache()
    })

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(result.current.models[0].name).toBe('updated')
  })

  it('forces fresh fetch on refetch()', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(mockResponse([{ name: 'first' }]))
      .mockResolvedValueOnce(mockResponse([{ name: 'second' }]))
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useModelsCache({ enabled: true }))
    await act(async () => {})
    expect(result.current.models[0].name).toBe('first')

    await act(async () => {
      await result.current.refetch()
    })

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(result.current.models[0].name).toBe('second')
  })

  it('drops out-of-order stale responses', async () => {
    const oldReq = deferred<Response>()
    const newReq = deferred<Response>()

    const fetchMock = vi
      .fn()
      .mockReturnValueOnce(oldReq.promise)
      .mockReturnValueOnce(newReq.promise)
    vi.stubGlobal('fetch', fetchMock)

    const { result } = renderHook(() => useModelsCache({ enabled: true }))

    // Trigger forced refetch before first request resolves
    await act(async () => {
      void fetchModels(true)
    })

    // Resolve newer request first
    await act(async () => {
      newReq.resolve(mockResponse([{ name: 'newer-model' }]))
    })
    expect(result.current.models[0].name).toBe('newer-model')

    // Resolve older request afterwards — must be ignored!
    await act(async () => {
      oldReq.resolve(mockResponse([{ name: 'older-model' }]))
    })
    expect(result.current.models[0].name).toBe('newer-model')
  })

  it('aborts in-flight request when all consumers unmount', () => {
    const fetchMock = vi.fn().mockReturnValue(new Promise(() => {}))
    vi.stubGlobal('fetch', fetchMock)

    const { unmount } = renderHook(() => useModelsCache({ enabled: true }))
    const signal = fetchMock.mock.calls[0][1]?.signal as AbortSignal
    expect(signal.aborted).toBe(false)

    unmount()
    expect(signal.aborted).toBe(true)
  })
})

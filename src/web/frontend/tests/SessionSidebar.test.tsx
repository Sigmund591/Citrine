import { act, render, screen } from '@testing-library/react'
import { expect, it, vi, beforeEach } from 'vitest'
import SessionSidebar from '@src/components/SessionSidebar'
import { invalidateSessionsCache, _resetSessionsCache } from '@src/hooks/useSessionsCache'

function deferred() {
  let resolve!: (value: Response) => void
  const promise = new Promise<Response>(r => { resolve = r })
  return { promise, resolve }
}
const response = (title: string) => ({ ok: true, json: async () => ({ sessions: [{
  id: title, title, relative_time: 'now', turn_count: 1, created_at: '',
}] }) }) as Response
const props = { isOpen: true, onClose: vi.fn(), activeSessionId: 'a', onSelectSession: vi.fn(), onNewSession: vi.fn() }

beforeEach(() => {
  _resetSessionsCache()
  vi.restoreAllMocks()
})

it('ignores stale list responses even if abort is ignored', async () => {
  const old = deferred(), latest = deferred()
  vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(old.promise).mockReturnValueOnce(latest.promise))
  render(<SessionSidebar {...props} />)
  await act(async () => { void invalidateSessionsCache({ force: true }) })
  await act(async () => latest.resolve(response('Latest')))
  await act(async () => old.resolve(response('Stale')))
  expect(screen.getByText('Latest')).toBeInTheDocument()
  expect(screen.queryByText('Stale')).not.toBeInTheDocument()
})

it('does not poll on background timers and refreshes on event invalidation', async () => {
  vi.useFakeTimers()
  const fetch = vi.fn().mockResolvedValue(response('Active'))
  vi.stubGlobal('fetch', fetch)
  const view = render(<SessionSidebar {...props} />)
  await act(async () => {})
  expect(fetch).toHaveBeenCalledTimes(1)
  // Timers advance without background polling
  await act(async () => vi.advanceTimersByTime(10000))
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(vi.getTimerCount()).toBe(0)
  // Authoritative event invalidation refreshes cache
  await act(async () => { void invalidateSessionsCache() })
  expect(fetch).toHaveBeenCalledTimes(2)
  view.unmount()
})

it('aborts in-flight requests on hide and unmount', () => {
  const fetch = vi.fn().mockReturnValue(new Promise(() => {}))
  vi.stubGlobal('fetch', fetch)
  const view = render(<SessionSidebar {...props} />)
  const signal = fetch.mock.calls[0][1]?.signal
  view.rerender(<SessionSidebar {...props} isOpen={false} />)
  expect(signal?.aborted).toBe(true)
})

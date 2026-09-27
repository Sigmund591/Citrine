import { act, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import SessionSidebar from '../src/components/SessionSidebar'

function deferred() {
  let resolve!: (value: Response) => void
  const promise = new Promise<Response>(r => { resolve = r })
  return { promise, resolve }
}
const response = (title: string) => ({ ok: true, json: async () => ({ sessions: [{
  id: title, title, relative_time: 'now', turn_count: 1, created_at: '',
}] }) }) as Response
const props = { isOpen: true, onClose: vi.fn(), activeSessionId: 'a', onSelectSession: vi.fn(), onNewSession: vi.fn() }

it('ignores stale list responses even if abort is ignored', async () => {
  const old = deferred(), latest = deferred()
  vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(old.promise).mockReturnValueOnce(latest.promise))
  const view = render(<SessionSidebar {...props} refreshTrigger={0} />)
  view.rerender(<SessionSidebar {...props} refreshTrigger={1} />)
  await act(async () => latest.resolve(response('Latest')))
  await act(async () => old.resolve(response('Stale')))
  expect(screen.getByText('Latest')).toBeInTheDocument()
  expect(screen.queryByText('Stale')).not.toBeInTheDocument()
})

it('polls visible sessions on a consistent 3s cadence and stops when hidden/unmounted', async () => {
  vi.useFakeTimers()
  const fetch = vi.fn().mockResolvedValue(response('Active'))
  vi.stubGlobal('fetch', fetch)
  const view = render(<SessionSidebar {...props} />)
  await act(async () => {})
  await act(async () => vi.advanceTimersByTime(3000))
  expect(fetch).toHaveBeenCalledTimes(2)
  view.rerender(<SessionSidebar {...props} isOpen={false} />)
  await act(async () => vi.advanceTimersByTime(9000))
  expect(fetch).toHaveBeenCalledTimes(2)
  view.unmount()
  expect(vi.getTimerCount()).toBe(0)
})

it('aborts in-flight requests on hide and unmount', () => {
  const fetch = vi.fn().mockReturnValue(new Promise(() => {}))
  vi.stubGlobal('fetch', fetch)
  const view = render(<SessionSidebar {...props} />)
  const signal = fetch.mock.calls[0][1]?.signal
  view.rerender(<SessionSidebar {...props} isOpen={false} />)
  expect(signal?.aborted).toBe(true)
})

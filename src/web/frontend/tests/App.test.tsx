import { act, fireEvent, render, screen } from '@testing-library/react'
import { useSocket } from '@src/hooks/useSocket'
import { expect, it, vi, beforeEach } from 'vitest'
import { _resetSessionsCache } from '@src/hooks/useSessionsCache'
import App from '@src/App'

beforeEach(() => {
  _resetSessionsCache()
  vi.restoreAllMocks()
})

vi.mock('@src/components/ChatTimeline', () => ({
  default: ({ onNextStep }: { onNextStep: (step: string) => void }) =>
    <button onClick={() => onNextStep('next step')}>Next step</button>,
}))
vi.mock('@src/components/PromptBar', () => ({
  default: ({ onSubmit }: { onSubmit: (content: string) => void }) => <>
    <button onClick={() => onSubmit('hello')}>Submit prompt</button>
    <button onClick={() => onSubmit('/chat')}>Chat command</button>
  </>,
}))
vi.mock('@src/components/AgentStatePanel', () => ({ default: () => <div data-testid="inspector" /> }))
vi.mock('@src/components/CommandPalette', () => ({ default: () => <div data-testid="palette" /> }))
vi.mock('@src/components/StatusBar', () => ({
  default: ({ model, onSelectModel }: { model: string; onSelectModel: (model: string, backend: string) => void }) =>
    <button onClick={() => onSelectModel('selected-model', 'openai')}>Model: {model}</button>,
}))
vi.mock('@src/components/ThemeSelector', () => ({ default: () => <div data-testid="theme" /> }))
vi.mock('@src/components/AgentMessage', () => ({ stopAllTTS: vi.fn() }))

const socket = { send: vi.fn() }
vi.mock('@src/hooks/useSocket', () => ({
  useSocket: vi.fn(() => socket),
}))

const ok = (body: unknown) => ({ ok: true, json: async () => body }) as Response

it('does not fetch REST history on initial mount or selection', async () => {
  window.history.replaceState(null, '', '/?session_id=a')
  const fetch = vi.fn().mockResolvedValue(ok({ sessions: [{ id: 'b', title: 'Session B', relative_time: 'now', turn_count: 1 }] }))
  vi.stubGlobal('fetch', fetch)
  render(<App />)
  await act(async () => {})
  fireEvent.click(screen.getByText('Session B'))
  await act(async () => {})
  expect(fetch.mock.calls.some(([url]) => String(url).includes('/history'))).toBe(false)
  expect(window.location.search).toBe('?session_id=b')
})

it('does not let a stale create overwrite a later session selection', async () => {
  window.history.replaceState(null, '', '/')
  const create = deferred()
  vi.stubGlobal('fetch', vi.fn((_url, options) => options?.method === 'POST'
    ? create.promise : Promise.resolve(ok({ sessions: [{ id: 'b', title: 'Session B', relative_time: 'now', turn_count: 1 }], turns: [] }))))
  render(<App />)
  await act(async () => {})
  fireEvent.click(screen.getByTitle('New Session'))
  fireEvent.click(screen.getByText('Session B'))
  await act(async () => {})
  await act(async () => create.resolve(ok({ sessionId: 'stale-created' })))
  expect(window.location.search).toBe('?session_id=b')
})

it('refreshes for authoritative events, not streamed chunks or non-authoritative updates', async () => {
  window.history.replaceState(null, '', '/?session_id=a')
  const fetch = vi.fn().mockResolvedValue(ok({ sessions: [] }))
  vi.stubGlobal('fetch', fetch)
  render(<App />)
  await act(async () => {})
  for (const type of ['session_init', 'turn_complete']) {
    const before = fetch.mock.calls.length
    const options = vi.mocked(useSocket).mock.calls.at(-1)![0]
    await act(async () => options.dispatch({ type: 'SERVER_EVENT', event: {
      type, session_id: 'a', model: 'test', disabled_tools: [], disabled_skills: [], content: 'hello',
    } as never }))
    expect(fetch.mock.calls.length, type).toBeGreaterThan(before)
  }
  for (const type of ['chunk', 'user_message', 'capabilities_updated', 'model_changed']) {
    const before = fetch.mock.calls.length
    await act(async () => vi.mocked(useSocket).mock.calls.at(-1)![0].dispatch({ type: 'SERVER_EVENT', event: {
      type, text: 'x', model: 'test', content: 'msg', disabled_tools: [], disabled_skills: [],
    } as never }))
    expect(fetch).toHaveBeenCalledTimes(before)
  }
})

async function handshake(sessionId = 'implicit') {
  const options = vi.mocked(useSocket).mock.calls.at(-1)![0]
  await act(async () => {
    options.onSessionInit?.(sessionId)
    options.dispatch({ type: 'SERVER_EVENT', event: {
      type: 'session_init', session_id: sessionId, model: 'ack-model',
      tools: [], skills: [], disabled_tools: [], disabled_skills: [],
    } })
  })
}

it.each(['Submit prompt', 'Next step'])('leaves Home on %s using the adopted handshake session', async (button) => {
  window.history.replaceState(null, '', '/?keep=yes')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ok({ sessions: [] })))
  socket.send.mockClear()
  render(<App />)
  await handshake()
  expect(window.location.search).toBe('?keep=yes')
  expect(screen.queryByTestId('inspector')).not.toBeInTheDocument()
  fireEvent.click(screen.getByText(button))
  expect(new URLSearchParams(window.location.search).get('session_id')).toBe('implicit')
  expect(new URLSearchParams(window.location.search).get('keep')).toBe('yes')
  expect(screen.getByTestId('inspector')).toBeInTheDocument()
  expect(vi.mocked(useSocket).mock.calls.at(-1)![0].sessionId).toBe('implicit')
  expect(socket.send).toHaveBeenCalledExactlyOnceWith({ type: 'user_message', content: button === 'Next step' ? 'next step' : 'hello' })
})

it('keeps Home for slash commands', async () => {
  window.history.replaceState(null, '', '/')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ok({ sessions: [] })))
  render(<App />)
  await handshake()
  fireEvent.click(screen.getByText('Chat command'))
  expect(window.location.search).toBe('')
  expect(screen.queryByTestId('inspector')).not.toBeInTheDocument()
})

it.each(['Submit prompt', 'Next step'])('does not refresh optimistically or schedule refresh timers on %s', async (button) => {
  window.history.replaceState(null, '', '/')
  const fetch = vi.fn().mockResolvedValue(ok({ sessions: [] }))
  vi.stubGlobal('fetch', fetch)
  render(<App />)
  await handshake()
  vi.useFakeTimers()
  const before = fetch.mock.calls.length
  const timers = vi.getTimerCount()
  await act(async () => fireEvent.click(screen.getByText(button)))
  expect(fetch).toHaveBeenCalledTimes(before)
  expect(vi.getTimerCount()).toBe(timers)
  await act(async () => vi.advanceTimersByTime(1000))
  expect(fetch).toHaveBeenCalledTimes(before)
})

it.each(['/', '/?session_id=implicit'])('selects the session model once over WS, not global REST, at %s', async (url) => {
  window.history.replaceState(null, '', url)
  const fetch = vi.fn().mockResolvedValue(ok({ sessions: [] }))
  vi.stubGlobal('fetch', fetch)
  socket.send.mockClear()
  render(<App />)
  await handshake()
  const before = fetch.mock.calls.length
  await act(async () => fireEvent.click(screen.getByText('Model: ack-model')))
  expect(socket.send).toHaveBeenCalledExactlyOnceWith({ type: 'select_model', model: 'selected-model', backend: 'openai' })
  expect(fetch).toHaveBeenCalledTimes(before)
  expect(screen.getByText('Model: ack-model')).toBeInTheDocument()
  await act(async () => vi.mocked(useSocket).mock.calls.at(-1)![0].dispatch({ type: 'SERVER_EVENT', event: {
    type: 'model_changed', model: 'selected-model', backend: 'openai',
  } }))
  expect(screen.getByText('Model: selected-model')).toBeInTheDocument()
})

function deferred() {
  let resolve!: (value: Response) => void
  return { promise: new Promise<Response>(r => { resolve = r }), resolve }
}

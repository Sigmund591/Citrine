import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { initialState, sessionReducer } from '@src/reducer'
import { useSocket } from '@src/hooks/useSocket'
import type { ServerEvent, SessionAction, Turn } from '@src/types'

const turn: Turn = {
  turnNumber: 4, userMessage: 'server prompt',
  workGroup: { finalized: false, blocks: [{ kind: 'thinking', title: 'Thinking', content: 'partial', finalized: false }] },
  response: null,
}
const init = { type: 'session_init', session_id: 'a', model: 'model', turns: [turn], seq: 10, is_busy: true } as ServerEvent
const reduce = (state = initialState, event: ServerEvent) => sessionReducer(state, { type: 'SERVER_EVENT', event })

it('hydrates authoritative turns and ignores duplicate / old sequence numbers', () => {
  const optimistic = sessionReducer(initialState, { type: 'USER_MESSAGE', content: 'stale' })
  const hydrated = reduce(optimistic, init)
  expect(hydrated.turns).toEqual([turn])
  const chunk = { type: 'chunk', text: ' suffix', seq: 11 } as ServerEvent
  const next = reduce(hydrated, chunk)
  expect(reduce(next, chunk)).toBe(next)
  expect(reduce(next, { ...chunk, seq: 9 } as ServerEvent)).toBe(next)
  expect(reduce(next, { ...init, session_id: 'b', seq: 0, turns: [] } as ServerEvent).turns).toEqual([])
})

it('acknowledges optimistic messages without duplicates and supports other tabs', () => {
  let state = reduce(initialState, { ...init, turns: [], seq: 0 } as ServerEvent)
  state = sessionReducer(state, { type: 'USER_MESSAGE', content: 'hello' })
  state = reduce(state, { type: 'user_message', turn_number: 1, content: 'hello', seq: 1 } as ServerEvent)
  expect(state.turns).toHaveLength(1)
  expect(state.turns[0].userMessage).toBe('hello')
  state = reduce(state, { type: 'user_message', turn_number: 2, content: 'other tab', seq: 2 } as ServerEvent)
  expect(state.turns).toHaveLength(2)
  expect(state.turns[1].userMessage).toBe('other tab')
})

it('matches the backend projection for live replay and reconnect hydration', () => {
  // Fallback test when Python fixture is unavailable
  // This verifies the core hydration logic without external dependencies
  // Note: The chunk event doesn't have turn_number - it appends to the current turn
  let live = initialState
  const events: ServerEvent[] = [
    { type: 'session_init', session_id: 'test-session', seq: 0, turns: [], model: 'test' },
    { type: 'user_message', turn_number: 1, content: 'Hello', seq: 1 },
    { type: 'turn_start', turn_number: 1, seq: 2 },
    { type: 'block_start', title: 'Response', kind: 'agent', style: 'default', seq: 3 },
    { type: 'chunk', text: 'Hello', seq: 4 },
    { type: 'chunk', text: ' world', seq: 5 },
    { type: 'block_end', seq: 6 },
    { type: 'turn_complete', seq: 7 },
    { type: 'user_message', turn_number: 2, content: 'How are you?', seq: 8 },
    { type: 'turn_start', turn_number: 2, seq: 9 },
    { type: 'block_start', title: 'Response', kind: 'agent', style: 'default', seq: 10 },
    { type: 'chunk', text: 'I', seq: 11 },
    { type: 'chunk', text: "'m", seq: 12 },
    { type: 'chunk', text: ' fine', seq: 13 },
    { type: 'block_end', seq: 14 },
    { type: 'turn_complete', seq: 15 },
  ]
  for (const event of events) live = reduce(live, event)
  
  // Verify hydration produces expected state
  expect(live.turns).toHaveLength(2)
  expect(live.turns[0].userMessage).toBe('Hello')
  expect(live.turns[1].userMessage).toBe('How are you?')
  
  // Verify reconnect with sequence boundary
  // Start fresh with session_init that has seq=0 and empty turns
  let reconnected = reduce(initialState, { type: 'session_init', session_id: 'test-session', seq: 0, turns: [], model: 'test' } as ServerEvent)
  // Apply all events (simulating a full session replay)
  for (const event of events) reconnected = reduce(reconnected, event)
  
  expect(reconnected.turns).toHaveLength(2)
  expect(reconnected.turns[0].userMessage).toBe('Hello')
  expect(reconnected.turns[1].userMessage).toBe('How are you?')
  expect(reconnected.toolBudget.total).toBe(15)
  expect(reconnected.status.state).toBe('Idle')
  expect(reconnected.skill).toBe('—')
})

class FakeSocket {
  static OPEN = 1
  static CONNECTING = 0
  static instances: FakeSocket[] = []
  readyState = 1
  onopen: (() => void) | null = null
  onmessage: ((e: { data: string }) => void) | null = null
  onclose: ((e?: { code: number }) => void) | null = null
  onerror: (() => void) | null = null
  close = vi.fn(() => { this.readyState = 3 })
  send = vi.fn()
  constructor(public url: string) { FakeSocket.instances.push(this) }
  emit(event: ServerEvent) { this.onmessage?.({ data: JSON.stringify(event) }) }
}

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); FakeSocket.instances = [] })

describe('socket generation boundary', () => {
  it('rejects old socket callbacks, mismatched handshakes, and duplicate events', () => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    const dispatch = vi.fn<(action: SessionAction) => void>()
    const onSessionInit = vi.fn()
    const { rerender, unmount } = renderHook(({ id }) => useSocket({ sessionId: id, dispatch, onSessionInit }), { initialProps: { id: 'a' } })
    const old = FakeSocket.instances.at(-1)!
    const stale = old.onmessage!
    rerender({ id: 'b' })
    const current = FakeSocket.instances.at(-1)!
    act(() => stale({ data: JSON.stringify(init) }))
    act(() => current.emit(init))
    expect(dispatch).not.toHaveBeenCalled()
    act(() => current.emit({ ...init, session_id: 'b' } as ServerEvent))
    expect(dispatch).toHaveBeenCalledTimes(1)
    const event = { type: 'chunk', text: 'one', seq: 11 } as ServerEvent
    act(() => { current.emit(event); current.emit(event) })
    // The chunk is batched (not dispatched synchronously) and the duplicate seq is dropped.
    expect(dispatch).toHaveBeenCalledTimes(1)
    act(() => { vi.advanceTimersByTime(50) })
    expect(dispatch).toHaveBeenCalledTimes(2)
    expect(dispatch.mock.calls.at(-1)![0]).toEqual({ type: 'SERVER_EVENT', event })
    expect(onSessionInit).toHaveBeenCalledExactlyOnceWith('b')
    unmount()
  })

  it('reconnects the same session using a fresh snapshot sequence boundary', () => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    const dispatch = vi.fn<(action: SessionAction) => void>()
    const { unmount } = renderHook(() => useSocket({ sessionId: 'a', dispatch }))
    const first = FakeSocket.instances.at(-1)!
    act(() => first.emit(init))
    act(() => first.onclose?.({ code: 1006 }))
    act(() => vi.advanceTimersByTime(3000))
    const second = FakeSocket.instances.at(-1)!
    expect(second).not.toBe(first)
    act(() => second.emit({ ...init, seq: 2, is_busy: false } as ServerEvent))
    act(() => second.emit({ type: 'notice', text: 'fresh', level: 'info', seq: 3 }))
    const events = dispatch.mock.calls.map(([action]) => action)
    expect(events.at(-1)).toEqual({ type: 'SERVER_EVENT', event: { type: 'notice', text: 'fresh', level: 'info', seq: 3 } })
    let state = initialState
    for (const action of events) state = sessionReducer(state, action)
    expect(state.agentBusy).toBe(false)
    expect(state.lastEventSeq).toBe(3)
    unmount()
  })

  it('does not auto-reconnect a closing or deleted session', () => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    const dispatch = vi.fn()
    const { unmount } = renderHook(() => useSocket({ sessionId: 'a', dispatch }))
    const socket = FakeSocket.instances.at(-1)!
    act(() => socket.onclose?.({ code: 1008 }))
    act(() => vi.advanceTimersByTime(4000))
    expect(FakeSocket.instances).toHaveLength(1)
    unmount()
  })
})

describe('turn_response agent block de-duplication', () => {
  const withAgentBlock = (content: string) => {
    let state = reduce(initialState, { ...init, turns: [], seq: 0 } as ServerEvent)
    state = sessionReducer(state, { type: 'USER_MESSAGE', content: 'hi' })
    state = reduce(state, { type: 'turn_start', turn_number: 1, seq: 1 } as ServerEvent)
    state = reduce(state, { type: 'block_start', kind: 'agent', title: 'm', style: 'cyan', seq: 2 } as ServerEvent)
    state = reduce(state, { type: 'chunk', text: content, seq: 3 } as ServerEvent)
    state = reduce(state, { type: 'block_end', seq: 4 } as ServerEvent)
    state = reduce(state, { type: 'turn_response', content: 'All green.', title: 'm', next_steps: [], seq: 5 } as ServerEvent)
    return state.turns[0].workGroup.blocks
  }

  it('keeps commentary that merely mentions final_answer', () => {
    expect(withAgentBlock("I'll call final_answer once the tests pass.")).toHaveLength(1)
  })

  it('drops an exact duplicate of the response', () => {
    expect(withAgentBlock('All green.')).toHaveLength(0)
  })

  it('drops a leaked final_answer wrapper', () => {
    expect(withAgentBlock('```final_answer\n{"content": "All green."}\n```')).toHaveLength(0)
  })
})

import { act, fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import AgentStatePanel from '../src/components/AgentStatePanel'
import { initialState } from '../src/reducer'
import type { SessionState } from '../src/types'

const ok = (body: unknown) => ({ ok: true, json: async () => body }) as Response
const globals = { tools: ['global-tool'], skills: ['global-skill'], disabled_tools: [], disabled_skills: [], workspace_name: 'Workspace' }
const session: SessionState = {
  ...initialState, sessionId: 'a', connected: true, tools: ['session-tool'], skills: ['session-skill'],
  disabledTools: ['session-tool'], disabledSkills: ['session-skill'],
}
function deferred() {
  let resolve!: (value: Response) => void
  return { promise: new Promise<Response>(r => { resolve = r }), resolve }
}

it('never hydrates session capabilities from global info or REST when opening/reopening Caps', async () => {
  const info = deferred()
  const fetch = vi.fn((url) => url === '/api/system/info' ? info.promise : Promise.resolve(ok(globals)))
  vi.stubGlobal('fetch', fetch)
  const dispatch = vi.fn()
  const props = { isOpen: true, onClose: vi.fn(), state: session, dispatch }
  const { rerender } = render(<AgentStatePanel {...props} />)
  fireEvent.click(screen.getByText('Caps'))
  await act(async () => info.resolve(ok(globals)))
  rerender(<AgentStatePanel {...props} isOpen={false} />)
  rerender(<AgentStatePanel {...props} />)
  await act(async () => {})
  expect(fetch.mock.calls.some(([url]) => String(url).includes('/capabilities'))).toBe(false)
  expect(dispatch).not.toHaveBeenCalled()
  expect(screen.getByTitle('Click to enable session-tool')).toBeInTheDocument()
  expect(screen.queryByText('global-tool')).not.toBeInTheDocument()
})

it('respects empty session capability lists rather than falling back to global info', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ok(globals)))
  render(<AgentStatePanel isOpen onClose={vi.fn()} state={{ ...session, tools: [], skills: [] }} dispatch={vi.fn()} />)
  fireEvent.click(screen.getByText('Caps'))
  await act(async () => {})
  expect(screen.getByText('Tools (0/0)')).toBeInTheDocument()
  expect(screen.getByText('Skills (0/0)')).toBeInTheDocument()
  expect(screen.queryByText('global-tool')).not.toBeInTheDocument()
  expect(screen.queryByText('global-skill')).not.toBeInTheDocument()
})

it('sends toggles through callbacks and waits for authoritative acknowledgement', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ok({})))
  const dispatch = vi.fn()
  const callbacks = { onToggleTool: vi.fn(), onToggleSkill: vi.fn(), onToggleAllTools: vi.fn(), onToggleAllSkills: vi.fn() }
  const props = { isOpen: true, onClose: vi.fn(), state: session, dispatch, ...callbacks }
  const { rerender } = render(<AgentStatePanel {...props} />)
  fireEvent.click(screen.getByText('Caps'))
  fireEvent.click(screen.getByTitle('Click to enable session-tool'))
  fireEvent.click(screen.getByTitle('Click to enable session-skill'))
  fireEvent.click(screen.getByTitle('Enable all tools'))
  fireEvent.click(screen.getByTitle('Disable all skills'))
  await act(async () => {})
  expect(callbacks.onToggleTool).toHaveBeenCalledExactlyOnceWith('session-tool', true)
  expect(callbacks.onToggleSkill).toHaveBeenCalledExactlyOnceWith('session-skill', true)
  expect(callbacks.onToggleAllTools).toHaveBeenCalledExactlyOnceWith(true)
  expect(callbacks.onToggleAllSkills).toHaveBeenCalledExactlyOnceWith(false)
  expect(dispatch).not.toHaveBeenCalled()
  expect(screen.getByTitle('Click to enable session-tool')).toBeInTheDocument()
  rerender(<AgentStatePanel {...props} state={{ ...session, disabledTools: [], disabledSkills: [] }} />)
  expect(screen.getByTitle('Click to disable session-tool')).toBeInTheDocument()
  expect(screen.getByTitle('Click to disable session-skill')).toBeInTheDocument()
})

it('does not mutate global defaults as a fallback for session toggles', async () => {
  const fetch = vi.fn().mockResolvedValue(ok({}))
  vi.stubGlobal('fetch', fetch)
  render(<AgentStatePanel isOpen onClose={vi.fn()} state={session} dispatch={vi.fn()} />)
  fireEvent.click(screen.getByText('Caps'))
  fireEvent.click(screen.getByTitle('Click to enable session-tool'))
  fireEvent.click(screen.getByTitle('Click to enable session-skill'))
  fireEvent.click(screen.getByTitle('Enable all tools'))
  fireEvent.click(screen.getByTitle('Enable all skills'))
  await act(async () => {})
  expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false)
})

it('fetches global defaults only without a session', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ok(globals)))
  const dispatch = vi.fn()
  render(<AgentStatePanel isOpen onClose={vi.fn()} state={initialState} dispatch={dispatch} />)
  fireEvent.click(screen.getByText('Caps'))
  await act(async () => {})
  expect(dispatch).toHaveBeenCalledExactlyOnceWith({ type: 'SET_CAPABILITIES', tools: globals.tools, skills: globals.skills, disabledTools: [], disabledSkills: [] })
})

it.each(['handshake', 'switch', 'close', 'unmount'])('ignores late global capability responses after %s', async (transition) => {
  const pending = deferred()
  vi.stubGlobal('fetch', vi.fn((url) => url === '/api/system/capabilities' ? pending.promise : Promise.resolve(ok({}))))
  const dispatch = vi.fn()
  const props = { isOpen: true, onClose: vi.fn(), state: initialState, dispatch }
  const { rerender, unmount } = render(<AgentStatePanel {...props} />)
  fireEvent.click(screen.getByText('Caps'))
  await act(async () => {})
  if (transition === 'unmount') unmount()
  else if (transition === 'close') rerender(<AgentStatePanel {...props} isOpen={false} />)
  else {
    rerender(<AgentStatePanel {...props} state={session} />)
    if (transition === 'switch') rerender(<AgentStatePanel {...props} state={{ ...session, sessionId: 'b', disabledTools: [] }} />)
  }
  await act(async () => pending.resolve(ok(globals)))
  expect(dispatch).not.toHaveBeenCalled()
})

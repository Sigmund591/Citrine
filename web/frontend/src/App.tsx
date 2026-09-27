// Citrine Web UI — Main App Component
// Assembles Header + SessionSidebar + ChatTimeline + StatusBar + PromptBar + CommandPalette.

import { useReducer, useCallback, useState, useEffect, useRef } from 'react'
import { sessionReducer, initialState } from './reducer'
import { useSocket } from './hooks/useSocket'
import ChatTimeline from './components/ChatTimeline'
import PromptBar from './components/PromptBar'
import StatusBar from './components/StatusBar'
import SessionSidebar from './components/SessionSidebar'
import CommandPalette from './components/CommandPalette'
import AgentStatePanel from './components/AgentStatePanel'
import ThemeSelector from './components/ThemeSelector'
import { stopAllTTS } from './components/AgentMessage'

export default function App() {
  const [state, dispatch] = useReducer(sessionReducer, initialState)
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [inspectorOpen, setInspectorOpen] = useState(false)

  // Determine initial session ID from URL query params once on mount
  const initialSessionIdRef = useRef<string | undefined>(
    new URLSearchParams(window.location.search).get('session_id') || undefined,
  )
  const [currentSessionId, setCurrentSessionId] = useState<string | undefined>(
    initialSessionIdRef.current,
  )

  // Whether the user is actively in a session (has a session_id in the URL)
  const inSession = Boolean(currentSessionId)

  // Sidebar refresh trigger
  const [sidebarRefreshKey, setSidebarRefreshKey] = useState(0)
  const refreshSidebar = useCallback(() => {
    setSidebarRefreshKey((k) => k + 1)
  }, [])

  // Auto-refresh sidebar when an agent turn completes
  const prevAgentBusy = useRef(state.agentBusy)
  useEffect(() => {
    if (prevAgentBusy.current && !state.agentBusy) {
      refreshSidebar()
    }
    prevAgentBusy.current = state.agentBusy
  }, [state.agentBusy, refreshSidebar])

  const handleSessionInit = useCallback((sessionId: string) => {
    setCurrentSessionId((prev) => prev || sessionId)
  }, [])

  const { send } = useSocket({
    sessionId: currentSessionId,
    dispatch,
    onSessionInit: handleSessionInit,
  })

  // Load history if launched with an existing session_id on initial mount
  useEffect(() => {
    const initialSessionId = initialSessionIdRef.current
    if (initialSessionId) {
      fetch(`/api/sessions/${encodeURIComponent(initialSessionId)}/history`)
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (data && data.turns) {
            dispatch({
              type: 'LOAD_SESSION',
              sessionId: initialSessionId,
              turns: data.turns,
              isBusy: data.isBusy,
            })
          }
        })
        .catch((err) => console.error('[Citrine] Failed to load initial session:', err))
    }
  }, [])

  // Global keyboard shortcuts (Ctrl+B, Ctrl+K, Ctrl+P, Ctrl+I)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
        e.preventDefault()
        setSidebarOpen((prev) => !prev)
      }
      if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'k' || e.key.toLowerCase() === 'p')) {
        e.preventDefault()
        setPaletteOpen((prev) => !prev)
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'i') {
        e.preventDefault()
        if (inSession) {
          setInspectorOpen((prev) => !prev)
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [inSession])

  const handleSelectSession = useCallback(async (sessionId: string) => {
    stopAllTTS()
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/history`)
      if (res.ok) {
        const data = await res.json()
        dispatch({
          type: 'LOAD_SESSION',
          sessionId,
          turns: data.turns || [],
          isBusy: data.isBusy,
        })
      }
    } catch (err) {
      console.error('[Citrine] Failed to load session history:', err)
    }
    setCurrentSessionId(sessionId)
    const url = new URL(window.location.href)
    url.searchParams.set('session_id', sessionId)
    window.history.replaceState(null, '', url.toString())
    refreshSidebar()
  }, [refreshSidebar])

  const handleNewSession = useCallback(async () => {
    stopAllTTS()
    try {
      const res = await fetch('/api/sessions', { method: 'POST' })
      if (res.ok) {
        const data = await res.json()
        const newId = data.sessionId
        setCurrentSessionId(newId)
        dispatch({ type: 'LOAD_SESSION', sessionId: newId, turns: [] })
        const url = new URL(window.location.href)
        url.searchParams.set('session_id', newId)
        window.history.replaceState(null, '', url.toString())
        refreshSidebar()
      }
    } catch (err) {
      console.error('[Citrine] Failed to create new session:', err)
    }
  }, [refreshSidebar])

  const handleGoHome = useCallback(async () => {
    stopAllTTS()
    try {
      const res = await fetch('/api/sessions', { method: 'POST' })
      if (res.ok) {
        const data = await res.json()
        const newId = data.sessionId
        setCurrentSessionId(undefined)
        dispatch({ type: 'LOAD_SESSION', sessionId: newId, turns: [] })
        setInspectorOpen(false)
        const url = new URL(window.location.href)
        url.searchParams.delete('session_id')
        window.history.replaceState(null, '', url.toString())
        refreshSidebar()
        return
      }
    } catch (err) {
      console.error('[Citrine] Failed to reset session on home:', err)
    }
    setCurrentSessionId(undefined)
    dispatch({ type: 'CLEAR_TIMELINE' })
    setInspectorOpen(false)
    const url = new URL(window.location.href)
    url.searchParams.delete('session_id')
    window.history.replaceState(null, '', url.toString())
    refreshSidebar()
  }, [refreshSidebar])

  const handleSubmit = useCallback(
    (content: string) => {
      stopAllTTS()
      // Check for slash commands
      if (content.startsWith('/')) {
        const cmd = content.toLowerCase().split(' ')[0]
        if (cmd === '/clear' || cmd === '/c') {
          dispatch({ type: 'CLEAR_TIMELINE' })
        } else if (cmd === '/sidebar' || cmd === '/sb') {
          setSidebarOpen((prev) => !prev)
        } else if (cmd === '/agent' || cmd === '/a') {
          dispatch({ type: 'SET_MODE', mode: 'agent' })
        } else if (cmd === '/chat') {
          dispatch({ type: 'SET_MODE', mode: 'chat' })
        } else if (cmd === '/plan' || cmd === '/p') {
          dispatch({ type: 'SET_MODE', mode: 'plan' })
        }
        send({ type: 'command', command: content })
        return
      }

      // Transition from home into active session upon submitting a message
      if (!currentSessionId && state.sessionId) {
        setCurrentSessionId(state.sessionId)
        const url = new URL(window.location.href)
        url.searchParams.set('session_id', state.sessionId)
        window.history.replaceState(null, '', url.toString())
      }

      // Optimistically add the user message to the timeline
      dispatch({ type: 'USER_MESSAGE', content })
      send({ type: 'user_message', content })

      // Immediately refresh sidebar so the new session with its title appears at once
      refreshSidebar()
      setTimeout(refreshSidebar, 350)
    },
    [send, currentSessionId, state.sessionId, refreshSidebar],
  )

  const handleAbort = useCallback(() => {
    stopAllTTS()
    send({ type: 'abort' })
  }, [send])

  const handleApprovalDecision = useCallback(
    (toolCallId: string, decision: 'approve' | 'reject') => {
      dispatch({
        type: 'RESOLVE_APPROVAL',
        toolCallId,
        decision: decision === 'approve' ? 'approved' : 'rejected',
      })
      send({
        type: 'approval_response',
        tool_call_id: toolCallId,
        decision,
      })
    },
    [send],
  )

  const [promptInitialValue, setPromptInitialValue] = useState<string | undefined>(undefined)
  const [promptInputKey, setPromptInputKey] = useState(0)

  const handleRewind = useCallback(
    (turnNumber: number, content: string) => {
      stopAllTTS()
      dispatch({ type: 'ROLLBACK_TURN', targetTurn: turnNumber })
      send({ type: 'rollback_turn', turn_number: turnNumber })
      setPromptInitialValue(content)
      setPromptInputKey((k) => k + 1)
    },
    [send],
  )

  const handleNextStep = useCallback(
    (step: string) => {
      if (!currentSessionId && state.sessionId) {
        setCurrentSessionId(state.sessionId)
        const url = new URL(window.location.href)
        url.searchParams.set('session_id', state.sessionId)
        window.history.replaceState(null, '', url.toString())
      }
      dispatch({ type: 'USER_MESSAGE', content: step })
      send({ type: 'user_message', content: step })
      refreshSidebar()
      setTimeout(refreshSidebar, 350)
    },
    [send, currentSessionId, state.sessionId, refreshSidebar],
  )

  const handleSelectModel = useCallback(
    async (modelName: string, backend?: string) => {
      dispatch({ type: 'SET_MODEL', model: modelName, backend })
      send({ type: 'select_model', model: modelName, backend })
      try {
        await fetch('/api/models/select', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ model: modelName, backend, session_id: state.sessionId }),
        })
      } catch (err) {
        console.error('[Citrine] Failed to select model via API:', err)
      }
    },
    [send, state.sessionId],
  )

  const handleToggleTool = useCallback(
    (name: string, enabled: boolean) => {
      send({ type: 'toggle_tool', name, enabled })
    },
    [send],
  )

  const handleToggleAllTools = useCallback(
    (enabled: boolean) => {
      send({ type: 'toggle_all_tools', enabled })
    },
    [send],
  )

  const handleToggleSkill = useCallback(
    (name: string, enabled: boolean) => {
      send({ type: 'toggle_skill', name, enabled })
    },
    [send],
  )

  const handleToggleAllSkills = useCallback(
    (enabled: boolean) => {
      send({ type: 'toggle_all_skills', enabled, skills: state.skills })
    },
    [send, state.skills],
  )

  return (
    <div className="flex h-screen bg-bg overflow-hidden">
      {/* Session Management Sidebar */}
      <SessionSidebar
        isOpen={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        activeSessionId={currentSessionId || null}
        onSelectSession={handleSelectSession}
        onNewSession={handleNewSession}
        refreshTrigger={sidebarRefreshKey}
      />

      {/* Main chat column */}
      <div className="flex-1 flex flex-col h-full min-w-0">
        {/* Top Header Bar */}
        <header className="flex items-center justify-between px-3 py-2 bg-surface/90 border-b border-rule backdrop-blur-sm z-20">
          <div className="flex items-center space-x-2.5">
            <button
              type="button"
              onClick={() => setSidebarOpen((prev) => !prev)}
              title="Toggle Sessions Sidebar (Ctrl+B)"
              className="p-1.5 rounded-md hover:bg-surface-hover text-dim hover:text-text-bright transition-colors"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h7" />
              </svg>
            </button>

            <div className="flex items-center space-x-2">
              <button
                type="button"
                onClick={handleGoHome}
                title="Return to home"
                className="font-bold text-sm tracking-tight text-text-bright flex items-center gap-1.5 hover:text-primary transition-colors cursor-pointer"
              >
                <span className="text-primary font-mono text-base">◆</span> Citrine
              </button>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-surface-bright text-accent border border-rule-subtle uppercase">
                {state.activeMode}
              </span>
            </div>
          </div>

          <div className="flex items-center space-x-2">
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="flex items-center space-x-2 px-2.5 py-1 rounded bg-bg/70 hover:bg-surface-hover text-dim hover:text-text border border-rule-subtle text-xs transition-colors"
              title="Open Command Palette (Ctrl+K)"
            >
              <span className="text-xs">Search commands…</span>
              <kbd className="hidden sm:inline-block text-[10px] font-mono px-1 bg-surface rounded border border-rule">
                ⌘K
              </kbd>
            </button>

            {inSession && (
              <button
                type="button"
                onClick={() => setInspectorOpen((prev) => !prev)}
                title="Toggle Agent Inspector (Ctrl+I)"
                className={`flex items-center space-x-1.5 px-2.5 py-1 rounded border text-xs transition-colors ${
                  inspectorOpen
                    ? 'bg-accent/20 text-accent border-accent/40 font-medium'
                    : 'bg-bg/70 hover:bg-surface-hover text-dim hover:text-text border-rule-subtle'
                }`}
              >
                <span className="text-sm select-none">◇</span>
                <span className="hidden sm:inline">Inspector</span>
                <kbd className="hidden md:inline-block text-[10px] font-mono px-1 bg-surface rounded border border-rule">
                  ⌘I
                </kbd>
              </button>
            )}

            {/* Theme Selector */}
            <ThemeSelector />

            <button
              type="button"
              onClick={handleNewSession}
              className="px-2.5 py-1 rounded bg-primary/15 text-primary hover:bg-primary/25 border border-primary/30 text-xs font-medium transition-colors flex items-center gap-1"
            >
              <span>+</span>
              <span className="hidden sm:inline">New Chat</span>
            </button>
          </div>
        </header>

        {/* Chat timeline — takes up all available space */}
        <ChatTimeline
          turns={state.turns}
          onNextStep={handleNextStep}
          onApprovalDecision={handleApprovalDecision}
          onRewind={handleRewind}
        />

        {/* Status bar */}
        <StatusBar
          status={state.status}
          toolBudget={state.toolBudget}
          connected={state.connected}
          agentBusy={state.agentBusy}
          model={state.model}
          backend={state.backend}
          onSelectModel={handleSelectModel}
        />

        {/* Prompt bar with integrated slash hints */}
        <PromptBar
          onSubmit={handleSubmit}
          onAbort={handleAbort}
          disabled={!state.connected || state.agentBusy}
          agentBusy={state.agentBusy}
          commands={state.commands}
          initialValue={promptInitialValue}
          inputKey={promptInputKey}
        />
      </div>

      {/* Agent State & Context Inspector Panel (only in sessions) */}
      {inSession && (
        <AgentStatePanel
          isOpen={inspectorOpen}
          onClose={() => setInspectorOpen(false)}
          state={state}
          dispatch={dispatch}
          onToggleTool={handleToggleTool}
          onToggleAllTools={handleToggleAllTools}
          onToggleSkill={handleToggleSkill}
          onToggleAllSkills={handleToggleAllSkills}
        />
      )}

      {/* Command Palette Modal (Ctrl+K / Ctrl+P) */}
      <CommandPalette
        isOpen={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        commands={state.commands}
        onRunCommand={handleSubmit}
        onNewSession={handleNewSession}
        onToggleSidebar={() => setSidebarOpen((prev) => !prev)}
        onToggleInspector={inSession ? () => setInspectorOpen((prev) => !prev) : undefined}
      />
    </div>
  )
}

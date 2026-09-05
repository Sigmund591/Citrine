// Citrine Web UI — Main App Component
// Assembles StatusBar + ChatTimeline + PromptBar and wires up the WebSocket.

import { useReducer, useCallback } from 'react'
import { sessionReducer, initialState } from './reducer'
import { useSocket } from './hooks/useSocket'
import ChatTimeline from './components/ChatTimeline'
import PromptBar from './components/PromptBar'
import StatusBar from './components/StatusBar'

export default function App() {
  const [state, dispatch] = useReducer(sessionReducer, initialState)
  const { send } = useSocket({ dispatch })

  const handleSubmit = useCallback(
    (content: string) => {
      // If it's a slash command, send as command
      if (content.startsWith('/')) {
        send({ type: 'command', command: content })
        return
      }
      // Optimistically add the user message to the timeline
      dispatch({ type: 'USER_MESSAGE', content })
      send({ type: 'user_message', content })
    },
    [send],
  )

  const handleAbort = useCallback(() => {
    send({ type: 'abort' })
  }, [send])

  const handleNextStep = useCallback(
    (step: string) => {
      dispatch({ type: 'USER_MESSAGE', content: step })
      send({ type: 'user_message', content: step })
    },
    [send],
  )

  return (
    <div className="flex flex-col h-screen bg-bg">
      {/* Chat timeline — takes up all available space */}
      <ChatTimeline turns={state.turns} onNextStep={handleNextStep} />

      {/* Status bar */}
      <StatusBar
        status={state.status}
        toolBudget={state.toolBudget}
        connected={state.connected}
        agentBusy={state.agentBusy}
        model={state.model}
      />

      {/* Prompt bar */}
      <PromptBar
        onSubmit={handleSubmit}
        onAbort={handleAbort}
        disabled={!state.connected || state.agentBusy}
        agentBusy={state.agentBusy}
      />
    </div>
  )
}

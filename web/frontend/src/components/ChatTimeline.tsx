// Citrine Web UI — ChatTimeline Component
// Scrollable message list that renders all turns.
// Mirrors the #chat-timeline VerticalScroll in the TUI.

import type { Turn } from '../types'
import { useAutoScroll } from '../hooks/useAutoScroll'
import UserMessage from './UserMessage'
import WorkGroup from './WorkGroup'
import AgentMessage from './AgentMessage'

interface ChatTimelineProps {
  turns: Turn[]
  onNextStep: (step: string) => void
}

export default function ChatTimeline({ turns, onNextStep }: ChatTimelineProps) {
  const { containerRef, sentinelRef, handleScroll } = useAutoScroll(turns)

  return (
    <div
      ref={containerRef}
      onScroll={handleScroll}
      className="flex-1 overflow-y-auto overflow-x-hidden"
    >
      {/* Welcome state */}
      {turns.length === 0 && (
        <div className="flex items-center justify-center h-full">
          <div className="text-center">
            <div className="text-4xl mb-4 select-none">◆</div>
            <h1 className="text-xl font-semibold text-text-bright mb-2">Citrine</h1>
            <p className="text-sm text-dim max-w-md">
              Unified Agentic System — ask anything to get started.
            </p>
          </div>
        </div>
      )}

      {/* Render turns */}
      {turns.map((turn) => (
        <div key={turn.turnNumber}>
          <UserMessage
            content={turn.userMessage}
            turnNumber={turn.turnNumber}
          />

          {turn.workGroup.blocks.length > 0 && (
            <WorkGroup
              blocks={turn.workGroup.blocks}
              finalized={turn.workGroup.finalized}
            />
          )}

          {turn.response && (
            <AgentMessage
              content={turn.response.content}
              title={turn.response.title}
              nextSteps={turn.response.nextSteps}
              onNextStep={onNextStep}
            />
          )}
        </div>
      ))}

      {/* Scroll sentinel */}
      <div ref={sentinelRef} className="h-4" />
    </div>
  )
}

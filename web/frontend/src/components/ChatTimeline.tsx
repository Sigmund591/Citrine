// Citrine Web UI — ChatTimeline Component
// Scrollable message list that renders all turns.
// Mirrors the #chat-timeline VerticalScroll in the TUI.

import type { Turn } from '../types'
import { useAutoScroll } from '../hooks/useAutoScroll'
import UserMessage from './UserMessage'
import WorkGroup from './WorkGroup'
import AgentMessage from './AgentMessage'
import DashboardBanner from './DashboardBanner'

interface ChatTimelineProps {
  turns: Turn[]
  onNextStep: (step: string) => void
  onApprovalDecision?: (toolCallId: string, decision: 'approve' | 'reject') => void
  onRewind?: (turnNumber: number, content: string) => void
}

export default function ChatTimeline({ turns, onNextStep, onApprovalDecision, onRewind }: ChatTimelineProps) {
  const { containerRef, sentinelRef, handleScroll } = useAutoScroll(turns)

  return (
    <div
      ref={containerRef}
      onScroll={handleScroll}
      className="flex-1 overflow-y-auto overflow-x-hidden"
    >
      {/* Welcome state — Dashboard Banner */}
      {turns.length === 0 && <DashboardBanner onSelectPrompt={onNextStep} />}

      {/* Render turns */}
      {turns.map((turn) => (
        <div key={turn.turnNumber}>
          <UserMessage
            content={turn.userMessage}
            turnNumber={turn.turnNumber}
            onRewind={onRewind}
          />

          {turn.workGroup.blocks.length > 0 && (
            <WorkGroup
              blocks={turn.workGroup.blocks}
              finalized={turn.workGroup.finalized}
              onApprovalDecision={onApprovalDecision}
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

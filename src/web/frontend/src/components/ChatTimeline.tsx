// Citrine Web UI — ChatTimeline Component
// Scrollable message list that renders all turns.
// Mirrors the #chat-timeline VerticalScroll in the TUI.

import React, { useMemo } from 'react'
import type { Turn } from '../types'
import { useAutoScroll } from '../hooks/useAutoScroll'
import UserMessage from './UserMessage'
import WorkGroup from './WorkGroup'
import AgentMessage from './AgentMessage'
import DashboardBanner from './DashboardBanner'
import { truncatedFilesBefore } from './truncationHistory'

interface ChatTimelineProps {
  turns: Turn[]
  onNextStep: (step: string) => void
  onApprovalDecision?: (toolCallId: string, decision: 'approve' | 'reject') => void
  onRewind?: (turnNumber: number, content: string) => void
}

interface TurnRowProps {
  turn: Turn
  turnIndex: number
  precedingTruncatedFiles?: ReadonlySet<string>
  onNextStep: (step: string) => void
  onApprovalDecision?: (toolCallId: string, decision: 'approve' | 'reject') => void
  onRewind?: (turnNumber: number, content: string) => void
}

const TurnRow = React.memo(
  function TurnRow({
    turn,
    precedingTruncatedFiles,
    onNextStep,
    onApprovalDecision,
    onRewind,
  }: TurnRowProps) {
    return (
      <div>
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
            truncatedFiles={precedingTruncatedFiles}
          />
        )}

        {turn.response && (
          <AgentMessage
            id={`turn-${turn.turnNumber}`}
            content={turn.response.content}
            title={turn.response.title}
            nextSteps={turn.response.nextSteps}
            onNextStep={onNextStep}
            tps={turn.response.tps}
            telemetry={turn.response.telemetry}
          />
        )}
      </div>
    )
  },
  (prev, next) => {
    if (prev.turn !== next.turn) return false
    if (prev.onNextStep !== next.onNextStep) return false
    if (prev.onApprovalDecision !== next.onApprovalDecision) return false
    if (prev.onRewind !== next.onRewind) return false
    if (prev.precedingTruncatedFiles === next.precedingTruncatedFiles) return true
    if (!prev.precedingTruncatedFiles && !next.precedingTruncatedFiles) return true
    if (
      prev.precedingTruncatedFiles &&
      next.precedingTruncatedFiles &&
      prev.precedingTruncatedFiles.size === next.precedingTruncatedFiles.size
    ) {
      for (const item of prev.precedingTruncatedFiles) {
        if (!next.precedingTruncatedFiles.has(item)) return false
      }
      return true
    }
    return false
  },
)

export default function ChatTimeline({ turns, onNextStep, onApprovalDecision, onRewind }: ChatTimelineProps) {
  const { containerRef, sentinelRef, handleScroll } = useAutoScroll(turns)

  const precedingTruncatedFiles = useMemo(
    () => truncatedFilesBefore(turns.map((turn) => turn.workGroup.blocks)),
    [turns],
  )

  return (
    <div
      ref={containerRef}
      onScroll={handleScroll}
      className="flex-1 overflow-y-auto overflow-x-hidden"
    >
      {/* Welcome state — Dashboard Banner */}
      {turns.length === 0 && <DashboardBanner onSelectPrompt={onNextStep} />}

      {/* Render turns */}
      {turns.map((turn, i) => (
        <TurnRow
          key={turn.turnNumber}
          turn={turn}
          turnIndex={i}
          precedingTruncatedFiles={precedingTruncatedFiles[i]}
          onNextStep={onNextStep}
          onApprovalDecision={onApprovalDecision}
          onRewind={onRewind}
        />
      ))}

      {/* Scroll sentinel */}
      <div ref={sentinelRef} className="h-4" />
    </div>
  )
}

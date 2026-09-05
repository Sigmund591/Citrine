// Citrine Web UI — UserMessage Component

interface UserMessageProps {
  content: string
  turnNumber: number
}

export default function UserMessage({ content, turnNumber }: UserMessageProps) {
  return (
    <div className="animate-fade-in">
      {/* Turn divider */}
      <div className="flex items-center gap-3 px-4 pt-4 pb-2">
        <div className="h-px flex-1 bg-rule-subtle" />
        <span className="text-[10px] text-dim font-mono uppercase tracking-wider">
          Turn {turnNumber}
        </span>
        <div className="h-px flex-1 bg-rule-subtle" />
      </div>

      {/* User bubble */}
      <div className="flex justify-end px-4 pb-2">
        <div className="max-w-[80%] bg-surface-hover rounded-2xl rounded-br-md px-4 py-2.5 border border-rule-subtle">
          <div className="flex items-center gap-2 mb-1">
            <span className="text-success text-[10px] font-mono uppercase tracking-wider">You</span>
          </div>
          <p className="text-sm leading-relaxed whitespace-pre-wrap break-words">{content}</p>
        </div>
      </div>
    </div>
  )
}

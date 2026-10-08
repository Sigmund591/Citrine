// Citrine Web UI — UserMessage Component
// Renders the user turn with turn divider, bubble, action toolbar, copy button, and rollback/rewind controls.

import { useState, useCallback, memo } from 'react'

interface UserMessageProps {
  content: string
  turnNumber: number
  onRewind?: (turnNumber: number, content: string) => void
}

function UserMessage({ content, turnNumber, onRewind }: UserMessageProps) {
  const [copied, setCopied] = useState(false)
  const [confirming, setConfirming] = useState(false)

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(content)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch (err) {
      console.error('Failed to copy prompt text:', err)
    }
  }, [content])

  const handleConfirmRewind = useCallback(() => {
    setConfirming(false)
    onRewind?.(turnNumber, content)
  }, [onRewind, turnNumber, content])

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
      <div className="flex justify-end px-4 pb-1">
        <div className="max-w-[80%] bg-surface-hover rounded-2xl rounded-br-md px-4 py-2.5 border border-rule-subtle shadow-sm">
          {/* Header */}
          <div className="flex items-center justify-between gap-3 mb-1">
            <div className="flex items-center gap-1.5">
              <div className="w-1.5 h-1.5 rounded-full bg-success" />
              <span className="text-success text-[10px] font-mono uppercase tracking-wider">You</span>
            </div>
            {onRewind && (
              <button
                type="button"
                onClick={() => setConfirming(true)}
                title="Rewind workspace & edit prompt"
                className="text-dim hover:text-accent p-0.5 rounded hover:bg-surface transition-colors cursor-pointer"
              >
                <svg
                  className="w-3.5 h-3.5"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                  <path d="M3 3v5h5" />
                </svg>
              </button>
            )}
          </div>
          <p className="text-sm leading-relaxed whitespace-pre-wrap break-words">{content}</p>
        </div>
      </div>

      {/* Action Toolbar / Confirmation below bubble */}
      <div className="flex justify-end px-4 pb-2">
        {confirming ? (
          <div className="inline-flex items-center gap-2.5 px-3 py-1.5 rounded-lg bg-surface border border-accent/40 shadow-md animate-fade-in text-xs">
            <span className="text-text-bright font-medium">Roll back workspace changes and edit this prompt?</span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={handleConfirmRewind}
                className="px-2.5 py-0.5 rounded bg-accent/20 hover:bg-accent/30 text-accent font-medium border border-accent/30 transition-colors cursor-pointer"
              >
                Confirm
              </button>
              <button
                type="button"
                onClick={() => setConfirming(false)}
                className="px-2 py-0.5 rounded hover:bg-surface-hover text-dim hover:text-text transition-colors cursor-pointer"
              >
                Cancel
              </button>
            </div>
          </div>
        ) : (
          <div className="flex items-center gap-2 mt-0.5 px-1 text-dim">
            {/* Copy Button */}
            <button
              type="button"
              onClick={handleCopy}
              title={copied ? 'Copied to clipboard' : 'Copy prompt'}
              className={`inline-flex items-center gap-1.5 px-2 py-0.5 text-xs rounded transition-all duration-150 cursor-pointer select-none ${
                copied
                  ? 'text-success bg-success/15 border border-success/30'
                  : 'text-dim hover:text-text-bright hover:bg-surface-hover border border-transparent'
              }`}
            >
              {copied ? (
                <>
                  <svg
                    className="w-3.5 h-3.5 text-success"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                  <span className="text-[11px] font-medium">Copied!</span>
                </>
              ) : (
                <>
                  <svg
                    className="w-3.5 h-3.5"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                  </svg>
                  <span className="text-[11px] font-medium">Copy</span>
                </>
              )}
            </button>

            {/* Rewind & Edit Button */}
            {onRewind && (
              <button
                type="button"
                onClick={() => setConfirming(true)}
                title="Roll back workspace changes and populate prompt for editing"
                className="inline-flex items-center gap-1.5 px-2 py-0.5 text-xs rounded text-dim hover:text-accent hover:bg-surface-hover border border-transparent transition-all duration-150 cursor-pointer select-none"
              >
                <svg
                  className="w-3.5 h-3.5"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                  <path d="M3 3v5h5" />
                </svg>
                <span className="text-[11px] font-medium">Rewind & Edit</span>
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default memo(UserMessage)

// Citrine Web UI — AgentMessage Component
// Renders the final response with markdown, mirroring src/ui/widgets/messages.py AgentMessage

import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'

interface AgentMessageProps {
  content: string
  title: string
  nextSteps: string[]
  onNextStep?: (step: string) => void
}

export default function AgentMessage({ content, title, nextSteps, onNextStep }: AgentMessageProps) {
  if (!content.trim()) return null

  return (
    <div className="px-4 py-3 animate-slide-up">
      <div className="max-w-full">
        {/* Header */}
        <div className="flex items-center gap-2 mb-2">
          <div className="w-1.5 h-1.5 rounded-full bg-accent" />
          <span className="text-[10px] text-accent font-mono uppercase tracking-wider">{title}</span>
        </div>

        {/* Markdown content */}
        <div className="markdown-content text-sm leading-relaxed">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            rehypePlugins={[rehypeHighlight]}
          >
            {content}
          </ReactMarkdown>
        </div>

        {/* Next steps */}
        {nextSteps.length > 0 && (
          <div className="flex flex-wrap gap-2 mt-3 pt-3 border-t border-rule-subtle">
            {nextSteps.map((step, i) => (
              <button
                key={i}
                onClick={() => onNextStep?.(step)}
                className="px-3 py-1.5 text-xs rounded-full border border-accent-dim text-accent
                         hover:bg-accent/10 hover:border-accent transition-all duration-200"
              >
                → {step}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

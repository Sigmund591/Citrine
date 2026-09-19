// Citrine Web UI — StreamingAgentBlock Component
// Renders an intermediate agent text block inside a WorkGroup (not the final response).
// Used for inline streaming content like tool_call JSON or mid-turn commentary.

import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'

interface StreamingAgentBlockProps {
  content: string
  title: string
  finalized: boolean
}

export default function StreamingAgentBlock({ content, title, finalized }: StreamingAgentBlockProps) {
  if (!content.trim()) return null

  return (
    <div className="mx-3 mb-2 animate-fade-in">
      <div className="flex items-center gap-2 mb-1">
        <div className={`w-1 h-1 rounded-full ${finalized ? 'bg-accent-dim' : 'bg-accent animate-pulse-subtle'}`} />
        <span className="text-[10px] text-dim font-mono uppercase tracking-wider">{title}</span>
      </div>
      <div className="markdown-content text-sm leading-relaxed pl-3 border-l border-accent-dim/30">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          rehypePlugins={[rehypeHighlight]}
          components={{
            table: ({ node, ...props }) => (
              <div className="my-3 overflow-x-auto max-w-full rounded-lg border border-rule bg-bg/40 shadow-inner">
                <table className="min-w-full border-collapse text-left" {...props} />
              </div>
            ),
          }}
        >
          {content}
        </ReactMarkdown>
      </div>
    </div>
  )
}

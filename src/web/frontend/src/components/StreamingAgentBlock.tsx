// Citrine Web UI — StreamingAgentBlock Component
// ─────────────────────────────────────────────────────────────────────────────
// Renders an intermediate agent text block inside a WorkGroup (not the final response).
// Used for inline streaming content like tool_call JSON or mid-turn commentary.
//
// Phase 2 — Incremental Markdown Rendering:
//  - Content is split into stable segments (completed paragraphs / closed code fences)
//    and a trailing open segment via splitMarkdownSegments.
//  - Stable segments are memoized so React never re-parses them on subsequent ticks.
//  - Highlighting (rehype-highlight) is deferred on open code blocks until closed/finalized.
//  - GFM tables spanning segment boundaries remain intact.
// ─────────────────────────────────────────────────────────────────────────────

import React, { useMemo, memo } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'
import { splitMarkdownSegments, type MarkdownSegment } from '../utils/markdownSegmenter'
import { sanitizeMarkdownContent } from '../utils/widgetMatcher'
import {
  MARKDOWN_COMPONENTS_FINALIZED as COMPONENTS_FINALIZED,
  MARKDOWN_COMPONENTS_STREAMING as COMPONENTS_STREAMING,
} from '../utils/markdownComponents'

interface StreamingAgentBlockProps {
  content: string
  title: string
  finalized: boolean
}


const REMARK_PLUGINS = [remarkGfm]
const REHYPE_PLUGINS_HIGHLIGHT = [rehypeHighlight]
const REHYPE_PLUGINS_EMPTY: any[] = []

interface MemoizedSegmentProps {
  segment: MarkdownSegment
  finalized: boolean
  enableHighlight: boolean
}

const MemoizedMarkdownSegment = React.memo(
  function MarkdownSegmentView({ segment, finalized, enableHighlight }: MemoizedSegmentProps) {
    const components = finalized ? COMPONENTS_FINALIZED : COMPONENTS_STREAMING
    const rehypePlugins = enableHighlight ? REHYPE_PLUGINS_HIGHLIGHT : REHYPE_PLUGINS_EMPTY

    return (
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={rehypePlugins}
        components={components}
      >
        {segment.text}
      </ReactMarkdown>
    )
  },
  (prevProps, nextProps) => {
    return (
      prevProps.segment.text === nextProps.segment.text &&
      prevProps.segment.isComplete === nextProps.segment.isComplete &&
      prevProps.finalized === nextProps.finalized &&
      prevProps.enableHighlight === nextProps.enableHighlight
    )
  }
)

function StreamingAgentBlock({ content, title, finalized }: StreamingAgentBlockProps) {
  const displayContent = sanitizeMarkdownContent(content)
  const { stableSegments, trailingSegment } = useMemo(
    () => splitMarkdownSegments(displayContent, finalized),
    [displayContent, finalized]
  )

  if (!displayContent.trim()) return null

  const displayTitle =
    !title || title === 'Thought / Plan' || title === 'Thought' || title.toLowerCase() === 'agent'
      ? 'Citrine'
      : title

  return (
    <div className="mx-3 mb-2 animate-fade-in">
      <div className="flex items-center gap-2 mb-1">
        <div className={`w-1 h-1 rounded-full ${finalized ? 'bg-accent-dim' : 'bg-accent animate-pulse-subtle'}`} />
        <span className="text-[10px] text-dim font-mono uppercase tracking-wider">{displayTitle}</span>
      </div>
      <div className="markdown-content text-sm leading-relaxed pl-3 border-l border-accent-dim/30">
        {stableSegments.map((segment) => (
          <MemoizedMarkdownSegment
            key={segment.id}
            segment={segment}
            finalized={finalized}
            enableHighlight={true}
          />
        ))}
        {trailingSegment && (
          <MemoizedMarkdownSegment
            key={trailingSegment.id}
            segment={trailingSegment}
            finalized={finalized}
            enableHighlight={finalized}
          />
        )}
      </div>
    </div>
  )
}

export default memo(StreamingAgentBlock)

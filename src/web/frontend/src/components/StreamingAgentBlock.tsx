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
import InteractiveWidget from './InteractiveWidget'
import ChartWidget from './ChartWidget'
import WidgetErrorBoundary from './WidgetErrorBoundary'
import CodeBlock from './CodeBlock'
import { splitMarkdownSegments, type MarkdownSegment } from '../utils/markdownSegmenter'

import {
  classifyWidget,
  isWidgetPre,
  extractTextFromChildren,
  sanitizeMarkdownContent,
} from '../utils/widgetMatcher'

interface StreamingAgentBlockProps {
  content: string
  title: string
  finalized: boolean
}

function createMarkdownComponents(isFinalized: boolean) {
  return {
    table: ({ node, ...props }: any) => (
      <div className="my-3 overflow-x-auto max-w-full rounded-lg border border-rule bg-bg/40 shadow-inner">
        <table className="min-w-full border-collapse text-left" {...props} />
      </div>
    ),
    pre: ({ node, children, ...props }: any) => {
      if (isWidgetPre(children)) {
        return <div className="not-prose my-1">{children}</div>
      }
      return <CodeBlock {...props}>{children}</CodeBlock>
    },
    code: ({ node, className, children, ...props }: any) => {
      const codeString = extractTextFromChildren(children).replace(/\n$/, '')
      const widget = classifyWidget(className, codeString)

      // 1. Declarative Chart (Line, Bar, Area)
      if (widget.kind === 'chart') {
        if (!isFinalized) {
          return (
            <div className="my-2 p-2.5 rounded-lg border border-primary/30 bg-primary/5 flex items-center gap-2 text-xs font-mono text-primary animate-pulse-subtle">
              <div className="w-2 h-2 rounded-full bg-primary animate-ping" />
              <span>Generating chart...</span>
            </div>
          )
        }
        return (
          <WidgetErrorBoundary rawContent={codeString} fallbackTitle="Chart Rendering Error">
            <ChartWidget specJson={codeString} />
          </WidgetErrorBoundary>
        )
      }

      // 2. Sandboxed Interactive HTML/SVG (Timeline sliders, maps, mini-apps)
      if (widget.kind === 'interactive') {
        if (!isFinalized) {
          return (
            <div className="my-2 p-2.5 rounded-lg border border-accent/30 bg-accent/5 flex items-center gap-2 text-xs font-mono text-accent animate-pulse-subtle">
              <div className="w-2 h-2 rounded-full bg-accent animate-ping" />
              <span>Building interactive widget...</span>
            </div>
          )
        }
        return (
          <WidgetErrorBoundary rawContent={codeString} fallbackTitle="Interactive Widget Error">
            <InteractiveWidget htmlContent={codeString} title={widget.title} />
          </WidgetErrorBoundary>
        )
      }

      return (
        <code className={className} {...props}>
          {children}
        </code>
      )
    },
  }
}

const COMPONENTS_FINALIZED = createMarkdownComponents(true)
const COMPONENTS_STREAMING = createMarkdownComponents(false)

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

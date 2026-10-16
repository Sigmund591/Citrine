// Purpose: Single source of truth for ReactMarkdown component maps across Citrine Web UI.
//          Pre-computes referentially stable component mappings for finalized and streaming states
//          to preserve iframe stability and eliminate duplicate widget dispatch.

import type { Components } from 'react-markdown'
import CodeBlock from '../components/CodeBlock'
import ChartWidget from '../components/ChartWidget'
import InteractiveWidget from '../components/InteractiveWidget'
import WidgetErrorBoundary from '../components/WidgetErrorBoundary'
import {
  classifyWidget,
  extractTextFromChildren,
  isWidgetPre,
} from './widgetMatcher'

export function createMarkdownComponents(isFinalized: boolean): Components {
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

export const MARKDOWN_COMPONENTS_FINALIZED: Components = createMarkdownComponents(true)
export const MARKDOWN_COMPONENTS_STREAMING: Components = createMarkdownComponents(false)

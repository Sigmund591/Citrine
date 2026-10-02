// Citrine Web UI — AgentMessage Component
// Renders the final response with markdown, mirroring src/tui/widgets/messages.py AgentMessage
// Includes an action toolbar with on-demand TTS synthesis and copy to clipboard.

import { useState, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'
import InteractiveWidget from './InteractiveWidget'
import ChartWidget from './ChartWidget'
import WidgetErrorBoundary from './WidgetErrorBoundary'
import CodeBlock from './CodeBlock'
import { useTextToSpeech } from '../hooks/useTextToSpeech'

function extractTextFromChildren(children: any): string {
  if (!children) return ''
  if (typeof children === 'string') return children
  if (typeof children === 'number') return String(children)
  if (Array.isArray(children)) {
    return children.map(extractTextFromChildren).join('')
  }
  if (children.props?.children) {
    return extractTextFromChildren(children.props.children)
  }
  return ''
}

interface AgentMessageProps {
  id?: string
  content: string
  title: string
  nextSteps: string[]
  onNextStep?: (step: string) => void
  tps?: number
  telemetry?: {
    duration?: number
    completion_tokens?: number
    prompt_tokens?: number
    tps?: number
    [key: string]: unknown
  }
}

function sanitizeMarkdownContent(raw: string): string {
  if (!raw) return ''
  const match = /^\s*```(?:markdown|md)\s*\n([\s\S]*)$/i.exec(raw)
  if (match) {
    return match[1].replace(/\n```\s*$/, '')
  }
  return raw
}

export default function AgentMessage({
  id,
  content,
  title,
  nextSteps,
  onNextStep,
  tps,
  telemetry,
}: AgentMessageProps) {
  const [copied, setCopied] = useState(false)
  const { state: ttsState, toggle: toggleTTS } = useTextToSpeech(id)

  const displayContent = sanitizeMarkdownContent(content)

  const handleToggleTTS = useCallback(() => {
    toggleTTS(displayContent)
  }, [toggleTTS, displayContent])

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(displayContent)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch (err) {
      console.error('Failed to copy text', err)
    }
  }, [displayContent])

  if (!displayContent.trim()) return null

  const hasTable = /\|.*\|/.test(displayContent)

  return (
    <div className="flex flex-col items-start px-4 pb-3 animate-slide-up">
      <div
        className={`w-fit min-w-0 bg-surface rounded-2xl rounded-bl-md px-4 py-3 sm:px-5 sm:py-3.5 border shadow-sm transition-all duration-200 ${
          ttsState === 'playing'
            ? 'border-accent/60 shadow-accent/10 ring-1 ring-accent/30'
            : 'border-rule-subtle'
        } ${
          hasTable ? 'max-w-[96%] sm:max-w-[92%]' : 'max-w-[85%] sm:max-w-[80%]'
        }`}
      >
        {/* Header */}
        <div className="flex items-center gap-2 mb-2">
          <div className={`w-1.5 h-1.5 rounded-full ${ttsState === 'playing' ? 'bg-accent animate-pulse' : 'bg-accent'}`} />
          <span className="text-[10px] text-accent font-mono uppercase tracking-wider">
            {!title || title.toLowerCase() === 'agent' ? 'Citrine' : title}
          </span>

          {/* Active Audio Playback Indicator */}
          {ttsState === 'playing' && (
            <div
              className="flex items-center gap-1.5 ml-1 px-1.5 py-0.5 rounded bg-accent/10 border border-accent/25 text-accent text-[10px] font-mono animate-fade-in select-none"
              data-testid="audio-playback-indicator"
              title="Reading aloud"
            >
              <span className="flex items-end gap-0.5 h-2.5">
                <span className="w-0.5 h-1.5 bg-accent rounded-full animate-pulse" />
                <span className="w-0.5 h-2.5 bg-accent rounded-full animate-pulse" style={{ animationDelay: '150ms' }} />
                <span className="w-0.5 h-2 bg-accent rounded-full animate-pulse" style={{ animationDelay: '300ms' }} />
              </span>
              <span className="text-[9px] uppercase tracking-wider font-semibold">Speaking</span>
            </div>
          )}
        </div>

        {/* Markdown content */}
        <div className="markdown-content text-sm leading-relaxed break-words">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            rehypePlugins={[rehypeHighlight]}
            components={{
              table: ({ node, ...props }) => (
                <div className="my-3 overflow-x-auto max-w-full rounded-lg border border-rule bg-bg/40 shadow-inner">
                  <table className="min-w-full border-collapse text-left" {...props} />
                </div>
              ),
              pre: ({ node, children, ...props }: any) => {
                const codeChild = Array.isArray(children) ? children[0] : children
                const className = codeChild?.props?.className || ''
                const codeText = extractTextFromChildren(codeChild?.props?.children)

                const isWidget =
                  className.includes('language-widget') ||
                  className.includes('language-chart') ||
                  className.includes('language-html:widget') ||
                  (className.includes('language-html') &&
                    (codeText.includes('<script') ||
                      codeText.includes('onclick=') ||
                      codeText.includes('onchange=')))

                if (isWidget) {
                  return <div className="not-prose my-1">{children}</div>
                }

                return <CodeBlock {...props}>{children}</CodeBlock>
              },
              code: ({ node, className, children, ...props }: any) => {
                const codeString = extractTextFromChildren(children).replace(/\n$/, '')
                const langMatch = /language-([\w:-]+)/.exec(className || '')
                const lang = langMatch ? langMatch[1].toLowerCase() : ''

                // 1. Declarative Chart (Line, Bar, Area)
                if (lang === 'widget:chart' || lang === 'chart' || lang === 'json:chart') {
                  return (
                    <WidgetErrorBoundary rawContent={codeString} fallbackTitle="Chart Rendering Error">
                      <ChartWidget specJson={codeString} />
                    </WidgetErrorBoundary>
                  )
                }

                // 2. Sandboxed Interactive HTML/SVG (Timeline sliders, maps, mini-apps)
                if (
                  lang === 'widget:html' ||
                  lang === 'html:widget' ||
                  lang === 'widget' ||
                  (lang === 'html' &&
                    (codeString.includes('<script') ||
                      codeString.includes('onclick=') ||
                      codeString.includes('onchange=')))
                ) {
                  return (
                    <WidgetErrorBoundary rawContent={codeString} fallbackTitle="Interactive Widget Error">
                      <InteractiveWidget htmlContent={codeString} />
                    </WidgetErrorBoundary>
                  )
                }

                return (
                  <code className={className} {...props}>
                    {children}
                  </code>
                )
              },
            }}
          >
            {displayContent}
          </ReactMarkdown>
        </div>
      </div>

      {/* Action Toolbar (outside the bubble) */}
      <div
        className={`flex items-center justify-between w-full mt-1.5 px-1 text-dim ${
          hasTable ? 'max-w-[96%] sm:max-w-[92%]' : 'max-w-[85%] sm:max-w-[80%]'
        }`}
      >
        {/* Left: TTS & Copy Buttons */}
        <div className="flex items-center gap-2">
          {/* TTS Speaker Button */}
          <button
            type="button"
            onClick={handleToggleTTS}
            title={
              ttsState === 'loading'
                ? 'Generating speech…'
                : ttsState === 'playing'
                ? 'Stop reading'
                : 'Read aloud'
            }
            className={`inline-flex items-center gap-1.5 px-2 py-0.5 text-xs rounded transition-all duration-150 cursor-pointer select-none ${
              ttsState === 'playing'
                ? 'text-accent bg-accent/15 border border-accent/30 shadow-sm'
                : ttsState === 'loading'
                ? 'text-primary bg-primary/10 border border-primary/20'
                : 'text-dim hover:text-text-bright hover:bg-surface-hover border border-transparent'
            }`}
          >
            {ttsState === 'loading' ? (
              <>
                <svg className="w-3.5 h-3.5 animate-spin text-primary" viewBox="0 0 24 24" fill="none">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" fill="none" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                </svg>
                <span className="text-[11px] font-medium">Generating…</span>
              </>
            ) : ttsState === 'playing' ? (
              <>
                <span className="relative flex h-2 w-2">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-accent opacity-75" />
                  <span className="relative inline-flex rounded-full h-2 w-2 bg-accent" />
                </span>
                <svg className="w-3.5 h-3.5 fill-current" viewBox="0 0 24 24">
                  <rect x="6" y="6" width="12" height="12" rx="2" />
                </svg>
                <span className="text-[11px] font-medium">Stop</span>
              </>
            ) : (
              <>
                <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                  <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                  <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                </svg>
                <span className="text-[11px] font-medium">Read</span>
              </>
            )}
          </button>

          {/* Copy Button */}
          <button
            type="button"
            onClick={handleCopy}
            title={copied ? 'Copied to clipboard' : 'Copy response'}
            className={`inline-flex items-center gap-1.5 px-2 py-0.5 text-xs rounded transition-all duration-150 cursor-pointer select-none ${
              copied
                ? 'text-success bg-success/15 border border-success/30'
                : 'text-dim hover:text-text-bright hover:bg-surface-hover border border-transparent'
            }`}
          >
            {copied ? (
              <>
                <svg className="w-3.5 h-3.5 text-success" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                <span className="text-[11px] font-medium">Copied!</span>
              </>
            ) : (
              <>
                <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                  <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                </svg>
                <span className="text-[11px] font-medium">Copy</span>
              </>
            )}
          </button>
        </div>

        {/* Right: Generation Telemetry (opposite Copy & TTS) */}
        {((tps !== undefined && tps > 0) || (telemetry?.tps !== undefined && Number(telemetry.tps) > 0)) && (
          <div className="text-[11px] font-mono text-dim/80 flex items-center gap-1.5 select-none shrink-0">
            <span>
              {Number(tps || telemetry?.tps).toFixed(1)} <span className="text-rule">tok/s</span>
            </span>
            {telemetry?.duration !== undefined && Number(telemetry.duration) > 0 && (
              <>
                <span className="text-rule">·</span>
                <span>{Number(telemetry.duration).toFixed(1)}s</span>
              </>
            )}
            {telemetry?.completion_tokens !== undefined && Number(telemetry.completion_tokens) > 0 && (
              <>
                <span className="text-rule">·</span>
                <span>{Number(telemetry.completion_tokens)} tok</span>
              </>
            )}
          </div>
        )}
      </div>

      {/* Next steps (outside the bubble) */}
      {nextSteps.length > 0 && (
        <div
          className={`flex flex-wrap gap-2 mt-2 px-1 ${
            hasTable ? 'max-w-[96%] sm:max-w-[92%]' : 'max-w-[85%] sm:max-w-[80%]'
          }`}
        >
          {nextSteps.map((step, i) => (
            <button
              key={i}
              onClick={() => onNextStep?.(step)}
              className="px-3 py-1.5 text-xs rounded-full border border-accent-dim text-accent
                       hover:bg-accent/10 hover:border-accent transition-all duration-200 cursor-pointer"
            >
              → {step}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

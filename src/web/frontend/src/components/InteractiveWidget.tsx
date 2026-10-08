// Citrine Web UI — InteractiveWidget Component
// Renders self-contained HTML/CSS/JS widgets safely inside an isolated, sandboxed iframe using srcDoc.
// Auto-resizes to content, isolates event messaging, and inherits active Citrine theme styling variables.

import { useState, useEffect, useMemo, useCallback, useRef, memo } from 'react'
import { DEFAULT_THEME_ID, THEMES } from '../themes'
import { resolveWidgetTitle } from '../utils/widgetMatcher'

// Widget iframes can't see the host stylesheet, so the host's resolved semantic tokens are injected as
// plain colors under the --c-* names that generated widget HTML already relies on.
const WIDGET_TOKENS = {
  bg: '--color-surface-base',
  surface: '--color-surface-elevated',
  text: '--color-text-primary',
  textBright: '--color-text-strong',
  accent: '--color-interactive-accent',
  primary: '--color-interactive-primary',
  rule: '--color-border-default',
} as const

function readThemeColors(): Record<keyof typeof WIDGET_TOKENS, string> {
  const fallback = THEMES[DEFAULT_THEME_ID].colors
  const colors: Record<keyof typeof WIDGET_TOKENS, string> = {
    bg: fallback.bg,
    surface: fallback.surface,
    text: fallback.text,
    textBright: fallback.textBright,
    accent: fallback.accent,
    primary: fallback.primary,
    rule: fallback.rule,
  }
  if (typeof window === 'undefined') return colors
  try {
    const computed = window.getComputedStyle(document.documentElement)
    for (const key of Object.keys(WIDGET_TOKENS) as (keyof typeof WIDGET_TOKENS)[]) {
      colors[key] = computed.getPropertyValue(WIDGET_TOKENS[key]).trim() || colors[key]
    }
  } catch {
    // Keep the default theme colors
  }
  return colors
}

interface InteractiveWidgetProps {
  htmlContent: string
  title?: string
}

function InteractiveWidget({ htmlContent, title }: InteractiveWidgetProps) {
  const iframeRef = useRef<HTMLIFrameElement>(null)
  const [iframeHeight, setIframeHeight] = useState<number>(320)
  const [showCode, setShowCode] = useState<boolean>(false)
  const [copied, setCopied] = useState<boolean>(false)
  const [reloadKey, setReloadKey] = useState<number>(0)
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false)

  // Derive human-readable title from title prop, <title> tag, or content type
  const resolvedTitle = useMemo(() => {
    return title || resolveWidgetTitle(htmlContent)
  }, [title, htmlContent])

  // Listen for resize messages strictly originating from THIS sandboxed iframe window
  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      try {
        if (!iframeRef.current || event.source !== iframeRef.current.contentWindow) {
          return
        }
        if (event.data && event.data.type === 'CITRINE_WIDGET_RESIZE') {
          const height = Number(event.data.height)
          if (!isNaN(height) && height > 40) {
            // Clamp height to a reasonable range (min 120px, max 850px)
            const target = Math.min(Math.max(height, 120), 850)
            // Deadband threshold: ignore minor subpixel vibrations (< 8px)
            setIframeHeight((prev) => (Math.abs(prev - target) < 8 ? prev : target))
          }
        }
      } catch {
        // Ignore cross-origin message parsing issues
      }
    }

    window.addEventListener('message', handleMessage)
    return () => window.removeEventListener('message', handleMessage)
  }, [])

  // Close fullscreen on Escape key
  useEffect(() => {
    if (!isFullscreen) return
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsFullscreen(false)
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [isFullscreen])

  // Safely construct the HTML document with injected theme variables
  const wrappedHtml = useMemo(() => {
    const theme = readThemeColors()

    return `<!DOCTYPE html>
<html>
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
      :root {
        --c-bg: ${theme.bg};
        --c-surface: ${theme.surface};
        --c-text: ${theme.text};
        --c-text-bright: ${theme.textBright};
        --c-accent: ${theme.accent};
        --c-primary: ${theme.primary};
        --c-rule: ${theme.rule};
      }
      *, *::before, *::after {
        box-sizing: border-box;
        font-variant-numeric: tabular-nums;
        font-feature-settings: "tnum";
      }
      html, body {
        margin: 0;
        padding: 0;
        background-color: transparent;
        color: var(--c-text);
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
        font-size: 14px;
        line-height: 1.5;
        overflow-x: hidden;
        height: auto !important;
        min-height: 0 !important;
        max-width: 100% !important;
      }
      #citrine-widget-root {
        padding: 12px;
        box-sizing: border-box;
        width: 100%;
        max-width: 100%;
        min-height: 0;
        overflow-x: hidden;
      }
      /* Prevent circular height oscillation feedback loops from 100vh or 100% containers */
      .wrap, [class*="wrap"], .container, [class*="container"] {
        min-height: auto !important;
        height: auto !important;
      }
      /* Prevent cards/widgets from blowing out or causing horizontal expansion */
      .card, [class*="card"], .widget, [class*="widget"] {
        max-width: 100% !important;
        box-sizing: border-box !important;
        overflow: hidden !important;
      }
      /* Ensure timer, counter, clock, and stopwatch numbers stay monospaced, never wrap/shift, and fit within boundaries */
      [class*="timer"], [id*="timer"], [class*="time"], [id*="time"],
      [class*="clock"], [id*="clock"], [class*="counter"], [id*="counter"],
      [class*="stopwatch"], [id*="stopwatch"] {
        font-variant-numeric: tabular-nums !important;
        font-feature-settings: "tnum" !important;
        max-width: 100% !important;
        overflow: hidden !important;
        text-overflow: ellipsis !important;
        white-space: nowrap !important;
        box-sizing: border-box !important;
      }
      svg {
        max-width: 100%;
        height: auto;
        display: block;
        margin: 0 auto;
      }
      button, input, select, textarea {
        font-family: inherit;
      }
    </style>
  </head>
  <body>
    <div id="citrine-widget-root">
      ${htmlContent}
    </div>

    <script>
      let lastReportedHeight = 0;
      let resizeTimer = null;

      function notifyHeight() {
        try {
          const root = document.getElementById('citrine-widget-root') || document.body;
          const rect = root.getBoundingClientRect();
          const height = Math.ceil(Math.max(rect.height, root.scrollHeight, root.offsetHeight));
          // Deadband threshold: ignore minor subpixel vibrations (>= 8px)
          if (height > 0 && Math.abs(height - lastReportedHeight) >= 8) {
            lastReportedHeight = height;
            window.parent.postMessage({ type: 'CITRINE_WIDGET_RESIZE', height: height }, '*');
          }
        } catch(e) {}
      }

      function debouncedNotifyHeight() {
        if (resizeTimer) clearTimeout(resizeTimer);
        resizeTimer = setTimeout(notifyHeight, 120);
      }

      window.addEventListener('load', notifyHeight);
      if (window.ResizeObserver) {
        try {
          const root = document.getElementById('citrine-widget-root') || document.body;
          new ResizeObserver(debouncedNotifyHeight).observe(root);
        } catch(e) {}
      }
      setTimeout(notifyHeight, 150);
      setTimeout(notifyHeight, 600);

      // Defensive guard against unfloored float seconds in timer displays (e.g. 01:30.1197000 -> 01:30, 02:1.1535 -> 02:01)
      if (window.MutationObserver) {
        try {
          const timerMo = new MutationObserver((mutations) => {
            for (let i = 0; i < mutations.length; i++) {
              const target = mutations[i].target.nodeType === 3 ? mutations[i].target.parentElement : mutations[i].target;
              if (!target || !target.matches) continue;
              if (
                target.matches('[class*="timer"], [id*="timer"], [class*="time"], [id*="time"], [class*="counter"], [id*="counter"], [class*="clock"], [id*="clock"]') ||
                target.closest('[class*="timer"], [id*="timer"]')
              ) {
                const txt = (target.textContent || '').trim();
                // Matches unfloored float seconds like 01:30.1197000 or 02:1.1535
                if (/^\\d{1,2}:\\d+\\.\\d{3,}$/.test(txt)) {
                  const parts = txt.split(':');
                  const mins = parts[0].padStart(2, '0');
                  const secs = parts[1].split('.')[0].padStart(2, '0');
                  target.textContent = mins + ':' + secs;
                }
              }
            }
          });
          const rootEl = document.getElementById('citrine-widget-root') || document.body;
          timerMo.observe(rootEl, { childList: true, subtree: true, characterData: true });
        } catch(e) {}
      }
    </script>
  </body>
</html>`
  }, [htmlContent, reloadKey])

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(htmlContent)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Ignore copy error
    }
  }, [htmlContent])

  const handleReload = useCallback(() => {
    setReloadKey((prev) => prev + 1)
  }, [])

  return (
    <div className="my-3.5 w-full rounded-xl border border-rule bg-surface/70 shadow-md overflow-hidden animate-fade-in">
      {/* Fullscreen Overlay View */}
      {isFullscreen && (
        <div className="fixed inset-0 z-50 flex flex-col bg-bg/95 backdrop-blur-md p-4 sm:p-6 animate-fade-in">
          <div className="flex items-center justify-between pb-3 border-b border-rule">
            <div className="flex items-center gap-2">
              <div className="w-2.5 h-2.5 rounded-full bg-accent animate-pulse-subtle" />
              <span className="font-mono text-sm text-accent font-medium">
                {resolvedTitle}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setIsFullscreen(false)}
              className="px-3 py-1 text-xs rounded bg-surface hover:bg-surface-hover text-text-bright border border-rule transition-colors cursor-pointer"
            >
              Close ✕
            </button>
          </div>
          <div className="flex-1 mt-3 rounded-xl overflow-hidden border border-rule bg-surface/40 shadow-2xl">
            <iframe
              srcDoc={wrappedHtml}
              sandbox="allow-scripts allow-forms allow-popups allow-modals"
              title={`${resolvedTitle} (Expanded)`}
              className="w-full h-full border-none block"
            />
          </div>
        </div>
      )}

      {/* Widget Header Toolbar */}
      <div className="flex items-center justify-between px-3 py-2 bg-surface border-b border-rule/70 text-xs select-none">
        <div className="flex items-center gap-2">
          <div className="w-2 h-2 rounded-full bg-accent animate-pulse-subtle" />
          <span className="font-mono text-[11px] text-accent tracking-wide font-medium">
            {resolvedTitle}
          </span>
        </div>

        <div className="flex items-center gap-1.5 text-dim">
          <button
            type="button"
            onClick={handleReload}
            title="Reload widget"
            className="p-1 hover:text-text-bright hover:bg-surface-hover rounded transition-colors duration-150 cursor-pointer"
          >
            <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-5.67" />
            </svg>
          </button>

          <button
            type="button"
            onClick={() => setIsFullscreen(true)}
            title="Expand widget to fullscreen"
            className="p-1 hover:text-text-bright hover:bg-surface-hover rounded transition-colors duration-150 cursor-pointer"
          >
            <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
            </svg>
          </button>

          <button
            type="button"
            onClick={() => setShowCode(!showCode)}
            title={showCode ? 'View interactive widget' : 'View HTML source'}
            className={`px-2 py-0.5 text-[11px] font-mono rounded transition-colors duration-150 cursor-pointer ${
              showCode
                ? 'bg-accent/20 text-accent border border-accent/40'
                : 'hover:text-text-bright hover:bg-surface-hover border border-transparent'
            }`}
          >
            {showCode ? 'Preview' : '</> Code'}
          </button>

          <button
            type="button"
            onClick={handleCopy}
            title="Copy widget source"
            className="p-1 hover:text-text-bright hover:bg-surface-hover rounded transition-colors duration-150 cursor-pointer"
          >
            {copied ? (
              <svg className="w-3.5 h-3.5 text-success" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="20 6 9 17 4 12" />
              </svg>
            ) : (
              <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </svg>
            )}
          </button>
        </div>
      </div>

      {/* Content Area: Either Live Sandboxed Iframe with srcDoc or Raw Code View */}
      {showCode ? (
        <pre className="p-3 text-xs font-mono text-dim leading-relaxed whitespace-pre-wrap break-words max-h-[400px] overflow-y-auto bg-bg/60">
          {htmlContent}
        </pre>
      ) : (
        <iframe
          ref={iframeRef}
          key={reloadKey}
          srcDoc={wrappedHtml}
          sandbox="allow-scripts allow-forms allow-popups allow-modals"
          title={resolvedTitle}
          style={{ height: `${iframeHeight}px` }}
          className="w-full border-none block"
        />
      )}
    </div>
  )
}

export default memo(InteractiveWidget)

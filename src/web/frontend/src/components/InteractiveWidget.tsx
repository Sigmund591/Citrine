// Citrine Web UI — InteractiveWidget Component
// Renders self-contained HTML/CSS/JS widgets safely inside an isolated, sandboxed iframe using srcDoc.
// Auto-resizes to content and inherits active Citrine theme styling variables.

import { useState, useEffect, useMemo, useCallback } from 'react'

interface InteractiveWidgetProps {
  htmlContent: string
  title?: string
}

export default function InteractiveWidget({ htmlContent, title }: InteractiveWidgetProps) {
  const [iframeHeight, setIframeHeight] = useState<number>(320)
  const [showCode, setShowCode] = useState<boolean>(false)
  const [copied, setCopied] = useState<boolean>(false)
  const [reloadKey, setReloadKey] = useState<number>(0)

  // Listen for resize messages from inside the sandboxed iframe
  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      try {
        if (event.data && event.data.type === 'CITRINE_WIDGET_RESIZE') {
          const height = Number(event.data.height)
          if (!isNaN(height) && height > 60) {
            // Clamp height to a reasonable range (min 150px, max 800px)
            setIframeHeight(Math.min(Math.max(height + 16, 150), 800))
          }
        }
      } catch {
        // Ignore cross-origin message parsing issues
      }
    }

    window.addEventListener('message', handleMessage)
    return () => window.removeEventListener('message', handleMessage)
  }, [])

  // Safely construct the HTML document with injected theme variables
  const wrappedHtml = useMemo(() => {
    let bgColor = '19 17 28'
    let surfaceColor = '26 27 46'
    let textColor = '192 202 245'
    let textBright = '220 224 245'
    let accentColor = '122 162 247'
    let primaryColor = '255 158 100'
    let ruleColor = '59 66 97'

    if (typeof window !== 'undefined') {
      try {
        const computed = window.getComputedStyle(document.documentElement)
        bgColor = computed.getPropertyValue('--c-bg').trim() || bgColor
        surfaceColor = computed.getPropertyValue('--c-surface').trim() || surfaceColor
        textColor = computed.getPropertyValue('--c-text').trim() || textColor
        textBright = computed.getPropertyValue('--c-text-bright').trim() || textBright
        accentColor = computed.getPropertyValue('--c-accent').trim() || accentColor
        primaryColor = computed.getPropertyValue('--c-primary').trim() || primaryColor
        ruleColor = computed.getPropertyValue('--c-rule').trim() || ruleColor
      } catch {
        // Fallback to defaults
      }
    }

    return `<!DOCTYPE html>
<html>
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
      :root {
        --c-bg: rgb(${bgColor});
        --c-surface: rgb(${surfaceColor});
        --c-text: rgb(${textColor});
        --c-text-bright: rgb(${textBright});
        --c-accent: rgb(${accentColor});
        --c-primary: rgb(${primaryColor});
        --c-rule: rgb(${ruleColor});
      }
      * {
        box-sizing: border-box;
      }
      body {
        margin: 0;
        padding: 12px;
        background-color: transparent;
        color: var(--c-text);
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
        font-size: 14px;
        line-height: 1.5;
        overflow-x: hidden;
      }
      button, input, select {
        font-family: inherit;
      }
    </style>
  </head>
  <body>
    ${htmlContent}

    <script>
      function notifyHeight() {
        try {
          const height = Math.max(
            document.body.scrollHeight || 0,
            document.documentElement.scrollHeight || 0,
            document.body.offsetHeight || 0
          );
          if (height > 0) {
            window.parent.postMessage({ type: 'CITRINE_WIDGET_RESIZE', height: height }, '*');
          }
        } catch(e) {}
      }

      window.addEventListener('load', notifyHeight);
      window.addEventListener('resize', notifyHeight);
      if (window.ResizeObserver) {
        try {
          new ResizeObserver(notifyHeight).observe(document.body);
        } catch(e) {}
      }
      setTimeout(notifyHeight, 100);
      setTimeout(notifyHeight, 500);
      setTimeout(notifyHeight, 1500);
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
      {/* Widget Header Toolbar */}
      <div className="flex items-center justify-between px-3 py-2 bg-surface border-b border-rule/70 text-xs select-none">
        <div className="flex items-center gap-2">
          <div className="w-2 h-2 rounded-full bg-accent animate-pulse-subtle" />
          <span className="font-mono text-[11px] text-accent tracking-wide font-medium">
            {title || 'Interactive Widget'}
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
          key={reloadKey}
          srcDoc={wrappedHtml}
          sandbox="allow-scripts"
          title={title || 'Interactive Widget'}
          style={{ height: `${iframeHeight}px` }}
          className="w-full border-none block transition-[height] duration-200"
        />
      )}
    </div>
  )
}

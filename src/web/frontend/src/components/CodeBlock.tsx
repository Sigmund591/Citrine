// Citrine Web UI — CodeBlock Component
// Renders markdown code blocks with an anchored copy button in the top-right corner.
// Keeps the copy button fixed in place while long code lines scroll horizontally.

import React, { useState, useCallback, useRef, useEffect } from 'react'

export function extractTextFromChildren(children: any): string {
  if (!children) return ''
  if (typeof children === 'string') return children
  if (typeof children === 'number') return String(children)
  if (Array.isArray(children)) {
    return children.map(extractTextFromChildren).join('')
  }
  if (children?.props?.children) {
    return extractTextFromChildren(children.props.children)
  }
  return ''
}

async function copyToClipboard(text: string): Promise<boolean> {
  if (navigator?.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // Fallback to legacy execCommand if clipboard API fails
    }
  }

  try {
    const textarea = document.createElement('textarea')
    textarea.value = text
    textarea.style.position = 'fixed'
    textarea.style.opacity = '0'
    textarea.style.pointerEvents = 'none'
    document.body.appendChild(textarea)
    textarea.focus()
    textarea.select()
    const successful = document.execCommand('copy')
    document.body.removeChild(textarea)
    return successful
  } catch (err) {
    console.error('Failed to copy code to clipboard:', err)
    return false
  }
}

interface CodeBlockProps extends React.HTMLAttributes<HTMLPreElement> {
  children?: React.ReactNode
}

export default function CodeBlock({ children, className = '', ...props }: CodeBlockProps) {
  const [copied, setCopied] = useState(false)
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    return () => {
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current)
      }
    }
  }, [])

  const handleCopy = useCallback(async () => {
    const rawCode = extractTextFromChildren(children).replace(/\n$/, '')
    if (!rawCode) return

    const ok = await copyToClipboard(rawCode)
    if (ok) {
      setCopied(true)
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current)
      }
      timeoutRef.current = setTimeout(() => {
        setCopied(false)
      }, 2000)
    }
  }, [children])

  return (
    <div className="code-block-wrapper relative group my-2.5 rounded-lg border border-rule-subtle bg-bg/90 overflow-hidden shadow-sm">
      {/* Upper-right copy button (icon-only) */}
      <div className="absolute top-2 right-2 z-10">
        <button
          type="button"
          onClick={handleCopy}
          title={copied ? 'Copied to clipboard' : 'Copy code'}
          aria-label={copied ? 'Copied code to clipboard' : 'Copy code to clipboard'}
          className={`flex items-center justify-center p-1.5 rounded-md border transition-all duration-150 cursor-pointer select-none backdrop-blur-sm shadow-sm ${
            copied
              ? 'text-success bg-success/15 border-success/30'
              : 'text-dim hover:text-text-bright bg-surface/80 hover:bg-surface-hover border-rule-subtle/80 opacity-75 group-hover:opacity-100 hover:opacity-100'
          }`}
        >
          {copied ? (
            <svg
              className="w-3.5 h-3.5 text-success animate-scale-in"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <polyline points="20 6 9 17 4 12" />
            </svg>
          ) : (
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
          )}
        </button>
      </div>

      {/* Code content */}
      <pre
        {...props}
        className={`p-3 sm:p-4 pr-10 sm:pr-12 overflow-x-auto whitespace-pre text-sm font-mono leading-normal m-0 bg-transparent border-0 ${className}`}
      >
        {children}
      </pre>
    </div>
  )
}

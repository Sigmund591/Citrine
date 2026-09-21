// Citrine Web UI — WidgetErrorBoundary Component
// Catches any rendering or lifecycle errors inside interactive widgets
// to prevent unmounting the chat timeline or causing black screen crashes.

import React, { Component, type ReactNode } from 'react'

interface Props {
  children: ReactNode
  fallbackTitle?: string
  rawContent?: string
}

interface State {
  hasError: boolean
  error: Error | null
  showRaw: boolean
}

export default class WidgetErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props)
    this.state = { hasError: false, error: null, showRaw: false }
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error, showRaw: false }
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    console.error('Widget render error caught by boundary:', error, errorInfo)
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="my-3 rounded-xl border border-danger/30 bg-surface/80 p-3 shadow-md text-xs font-mono">
          <div className="flex items-center justify-between text-danger mb-2">
            <div className="flex items-center gap-2">
              <span>⚠️</span>
              <span className="font-semibold">
                {this.props.fallbackTitle || 'Widget Rendering Error'}
              </span>
            </div>
            {this.props.rawContent && (
              <button
                type="button"
                onClick={() => this.setState((prev) => ({ showRaw: !prev.showRaw }))}
                className="px-2 py-0.5 text-[11px] rounded bg-surface-hover hover:text-text-bright transition-colors cursor-pointer"
              >
                {this.state.showRaw ? 'Hide Spec' : 'View Source'}
              </button>
            )}
          </div>

          <div className="text-dim text-[11px] mb-1">
            {this.state.error?.message || 'An unexpected error occurred while displaying this widget.'}
          </div>

          {this.state.showRaw && this.props.rawContent && (
            <pre className="mt-2 p-2 rounded bg-bg text-[11px] text-dim whitespace-pre-wrap break-words max-h-[300px] overflow-y-auto">
              {this.props.rawContent}
            </pre>
          )}
        </div>
      )
    }

    return this.props.children
  }
}

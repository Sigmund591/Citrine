// Citrine Web UI — InteractiveWidget Unit Tests
// Verifies iframe isolation, loop prevention, sandbox attributes, fullscreen mode, and toolbar actions.

import { render, screen, fireEvent, act } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import InteractiveWidget from '../src/components/InteractiveWidget'

describe('InteractiveWidget Component', () => {
  const sampleHtml = '<div id="test">Hello Interactive Widget</div>'

  it('renders sandboxed iframe with appropriate permissions and title', () => {
    const { container } = render(
      <InteractiveWidget htmlContent={sampleHtml} title="Test Mini App" />
    )

    expect(screen.getByText('Test Mini App')).toBeInTheDocument()
    const iframe = container.querySelector('iframe')
    expect(iframe).not.toBeNull()
    expect(iframe?.getAttribute('sandbox')).toBe('allow-scripts allow-forms allow-popups allow-modals')
    expect(iframe?.getAttribute('srcdoc')).toContain('Hello Interactive Widget')
    expect(iframe?.getAttribute('srcdoc')).toContain('id="citrine-widget-root"')
  })

  it('ignores resize message from foreign windows or untrusted sources', () => {
    const { container } = render(
      <InteractiveWidget htmlContent={sampleHtml} title="Isolated App" />
    )

    const iframe = container.querySelector('iframe')!
    const initialHeight = iframe.style.height || '320px'

    // Fire message with a different event.source (not iframe.contentWindow)
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data: { type: 'CITRINE_WIDGET_RESIZE', height: 750 },
          source: window, // Not the iframe content window!
        })
      )
    })

    // Height should remain unchanged
    expect(iframe.style.height).toBe(initialHeight)
  })

  it('updates height when resize message originates from its own iframe contentWindow', () => {
    const { container } = render(
      <InteractiveWidget htmlContent={sampleHtml} title="Auto-Resize App" />
    )

    const iframe = container.querySelector('iframe')!
    const contentWindow = (iframe as any).contentWindow || {}

    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data: { type: 'CITRINE_WIDGET_RESIZE', height: 520 },
          source: contentWindow,
        })
      )
    })

    expect(iframe.style.height).toBe('520px')
  })

  it('clamps height within min and max boundaries', () => {
    const { container } = render(
      <InteractiveWidget htmlContent={sampleHtml} />
    )

    const iframe = container.querySelector('iframe')!
    const contentWindow = (iframe as any).contentWindow || {}

    // Test minimum clamp (120px)
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data: { type: 'CITRINE_WIDGET_RESIZE', height: 50 },
          source: contentWindow,
        })
      )
    })
    expect(iframe.style.height).toBe('120px')

    // Test maximum clamp (850px)
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data: { type: 'CITRINE_WIDGET_RESIZE', height: 1200 },
          source: contentWindow,
        })
      )
    })
    expect(iframe.style.height).toBe('850px')
  })

  it('dampens subpixel height jitter with deadband hysteresis (< 8px)', () => {
    const { container } = render(
      <InteractiveWidget htmlContent={sampleHtml} />
    )

    const iframe = container.querySelector('iframe')!
    const contentWindow = (iframe as any).contentWindow || {}

    // First establish baseline height
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data: { type: 'CITRINE_WIDGET_RESIZE', height: 350 },
          source: contentWindow,
        })
      )
    })
    expect(iframe.style.height).toBe('350px')

    // Minor subpixel delta (< 8px, e.g. +3px) should be ignored to prevent vibration
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data: { type: 'CITRINE_WIDGET_RESIZE', height: 353 },
          source: contentWindow,
        })
      )
    })
    expect(iframe.style.height).toBe('350px')

    // Significant delta (>= 8px, e.g. +20px) should be applied
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data: { type: 'CITRINE_WIDGET_RESIZE', height: 370 },
          source: contentWindow,
        })
      )
    })
    expect(iframe.style.height).toBe('370px')
  })

  it('injects tabular numbers and overflow containment styles into srcdoc', () => {
    const { container } = render(
      <InteractiveWidget htmlContent={sampleHtml} />
    )

    const iframe = container.querySelector('iframe')!
    const srcDoc = iframe.getAttribute('srcdoc') || ''
    expect(srcDoc).toContain('tabular-nums')
    expect(srcDoc).toContain('tnum')
    expect(srcDoc).toContain('overflow: hidden')
    expect(srcDoc).toContain('text-overflow: ellipsis')
  })

  it('toggles code preview and hides iframe when View Code is clicked', () => {
    const { container } = render(
      <InteractiveWidget htmlContent={sampleHtml} />
    )

    expect(container.querySelector('iframe')).not.toBeNull()
    const codeBtn = screen.getByTitle(/view html source/i)
    fireEvent.click(codeBtn)

    // Now iframe is hidden and code pre is shown
    expect(container.querySelector('iframe')).toBeNull()
    expect(screen.getByText(sampleHtml)).toBeInTheDocument()

    // Clicking Preview restores the iframe
    const previewBtn = screen.getByTitle(/view interactive widget/i)
    fireEvent.click(previewBtn)
    expect(container.querySelector('iframe')).not.toBeNull()
  })

  it('opens and closes fullscreen overlay view', () => {
    render(
      <InteractiveWidget htmlContent={sampleHtml} title="Fullscreen App" />
    )

    const expandBtn = screen.getByTitle(/expand widget to fullscreen/i)
    fireEvent.click(expandBtn)

    // Fullscreen modal appears with close button
    const closeBtn = screen.getByRole('button', { name: /close/i })
    expect(closeBtn).toBeInTheDocument()

    // Close via Close button
    fireEvent.click(closeBtn)
    expect(screen.queryByRole('button', { name: /close/i })).toBeNull()

    // Open again and close via Escape key
    fireEvent.click(expandBtn)
    expect(screen.getByRole('button', { name: /close/i })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('button', { name: /close/i })).toBeNull()
  })

  it('resolves title automatically from <title> tag or SVG map content', () => {
    // 1. Title from <title> tag
    const htmlWithTitle = '<html><head><title>Roman Road Map</title></head><body><div>Content</div></body></html>'
    const { unmount } = render(<InteractiveWidget htmlContent={htmlWithTitle} />)
    expect(screen.getByText('Roman Road Map')).toBeInTheDocument()
    unmount()

    // 2. Default to Interactive Map when SVG is present without title
    const svgMapHtml = '<div class="c-map"><svg viewBox="0 0 640 1000"><polygon points="0,0 100,100" /></svg></div>'
    render(<InteractiveWidget htmlContent={svgMapHtml} />)
    expect(screen.getByText('Interactive Map')).toBeInTheDocument()
  })
})

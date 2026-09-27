import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useAutoScroll } from '../src/hooks/useAutoScroll'

const observers: { callback: ResizeObserverCallback; disconnect: ReturnType<typeof vi.fn> }[] = []
let height = 600
let viewport = 100

function Harness({ content = 'one', identity = 'a', enabled = true }: {
  content?: string; identity?: string; enabled?: boolean
}) {
  // Options deliberately exercise the new, backwards-compatible contract.
  const scroll = useAutoScroll(content, { identity, enabled, threshold: 35 })
  return <>
    <button onClick={scroll.jumpToBottom}>Resume</button>
    {enabled && <div data-testid="scroll" ref={scroll.containerRef} onScroll={scroll.handleScroll}>
      <div>{content}</div><div ref={scroll.sentinelRef} />
    </div>}
  </>
}

function resize() {
  act(() => {
    for (const observer of observers) observer.callback([], {} as ResizeObserver)
    vi.advanceTimersByTime(100)
  })
}

beforeEach(() => {
  height = 600
  viewport = 100
  observers.length = 0
  vi.useFakeTimers()
  vi.stubGlobal('ResizeObserver', class {
    disconnect = vi.fn()
    observe = vi.fn()
    unobserve = vi.fn()
    constructor(callback: ResizeObserverCallback) { observers.push({ callback, disconnect: this.disconnect }) }
  })
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(() => height)
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(() => viewport)
})

describe('useAutoScroll', () => {
  it('follows layout-only growth and resize without scrolling ancestor containers', () => {
    const ancestorScroll = vi.spyOn(Element.prototype, 'scrollIntoView')
    render(<Harness />)
    height = 900
    resize()
    expect(screen.getByTestId('scroll').scrollTop).toBe(800)
    expect(ancestorScroll).not.toHaveBeenCalled()
  })

  it('preserves paused position across content, layout and close/output-tab/reopen, then resumes', () => {
    const view = render(<Harness />)
    const el = screen.getByTestId('scroll')
    el.scrollTop = 120
    fireEvent.scroll(el)
    view.rerender(<Harness content="two" />)
    height = 900
    resize()
    expect(el.scrollTop).toBe(120)
    view.rerender(<Harness content="two" enabled={false} />)
    view.rerender(<Harness content="three" />)
    resize()
    expect(screen.getByTestId('scroll').scrollTop).toBe(120)
    fireEvent.click(screen.getByText('Resume'))
    expect(screen.getByTestId('scroll').scrollTop).toBe(800)
  })

  it('resets follow when session/tool identity changes', () => {
    const view = render(<Harness />)
    const el = screen.getByTestId('scroll')
    el.scrollTop = 100
    fireEvent.scroll(el)
    view.rerender(<Harness identity="b" />)
    resize()
    expect(el.scrollTop).toBe(500)
  })

  it('cancels trailing work on pause/unmount and can follow again after manually reaching bottom', () => {
    const view = render(<Harness />)
    view.rerender(<Harness content="two" />)
    const el = screen.getByTestId('scroll')
    el.scrollTop = 10
    fireEvent.scroll(el)
    act(() => vi.advanceTimersByTime(100))
    expect(el.scrollTop).toBe(10)
    el.scrollTop = 500
    fireEvent.scroll(el)
    height = 800
    resize()
    expect(el.scrollTop).toBe(700)
    view.rerender(<Harness content="three" />)
    view.unmount()
    act(() => vi.runOnlyPendingTimers())
    expect(vi.getTimerCount()).toBe(0)
    expect(observers.every(o => o.disconnect.mock.calls.length > 0)).toBe(true)
  })

  it('does not infer resume from a hidden/zero-height viewport', () => {
    render(<Harness />)
    const el = screen.getByTestId('scroll')
    el.scrollTop = 100
    fireEvent.scroll(el)
    height = 0
    viewport = 0
    fireEvent.scroll(el)
    height = 900
    viewport = 100
    resize()
    expect(el.scrollTop).toBe(100)
  })
})

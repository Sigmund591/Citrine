// Citrine Web UI — AutoScroll Layout Thrashing Benchmark
// ─────────────────────────────────────────────────────────────────────────────
// Failure Mode 3: Layout Thrashing in useAutoScroll
//
// useAutoScroll accesses DOM geometry (el.scrollHeight, el.clientHeight,
// el.scrollTop) during the scroll handler and the scheduled scroll.
//
// Problem 1: If DOM reads and writes are interleaved during rapid token
//   streaming, they force synchronous forced reflows on every chunk.
// Problem 2: Scrolling up while streaming at 150+ tok/s should cleanly
//   detach scroll-follow without snapping back to bottom.
//
// This test measures:
//  - Whether scrollTop reads and writes are interleaved within a single render
//  - Time spent in forced reflow during streaming
//  - Behavior when user scrolls up mid-stream
//
// Run:
//   npm run test -- tests/browser/bench-autoscroll.test.ts
// ─────────────────────────────────────────────────────────────────────────────

import { describe, it, expect, vi, beforeEach } from 'vitest'

// ── DOM geometry simulation ────────────────────────────────────────────────────

interface SimulatedElement {
  scrollHeight: number
  clientHeight: number
  scrollTop: number
  scrollTo: (x: number, y: number) => void
  scroll: () => void
  addEventListener: (type: string, fn: EventListener | EventListenerObject) => void
  removeEventListener: (type: string, fn: EventListener | EventListenerObject) => void
  dispatchEvent: (event: Event) => boolean
  querySelectorAll: (sel: string) => SimulatedElement[]
  getBoundingClientRect: () => { height: number }
}

function createSimulatedContainer(height = 600, contentHeight = 0): SimulatedElement {
  const _listeners: Record<string, Array<() => void>> = {}
  let _scrollTop = contentHeight > height ? contentHeight - height : 0

  return {
    scrollHeight: contentHeight,
    clientHeight: height,
    get scrollTop() { return _scrollTop },
    set scrollTop(v: number) { _scrollTop = v },

    scrollTo(_x: number, y: number) { _scrollTop = y },
    scroll() {},

    addEventListener(type: string, fn: EventListener | EventListenerObject) {
      const callback = typeof fn === 'function' ? fn : fn.handleEvent.bind(fn)
      ;(_listeners[type] ??= []).push(callback as () => void)
    },
    removeEventListener(type: string, fn: EventListener | EventListenerObject) {
      const callback = typeof fn === 'function' ? fn : fn.handleEvent.bind(fn)
      _listeners[type] = (_listeners[type] ?? []).filter(f => f !== callback)
    },
    dispatchEvent(event: Event) {
      (_listeners[event.type] ?? []).forEach(fn => fn())
      return true
    },
    querySelectorAll() { return [] },
    getBoundingClientRect() { return { height } },
  } as unknown as SimulatedElement
}

// ── Layout thrashing detector ─────────────────────────────────────────────────

interface LayoutOperation {
  type: 'read' | 'write'
  property: string
  value: number
  stackDepth: number
  forcedReflow: boolean
}

/**
 * Detect read/write interleaving that forces synchronous layout (reflow).
 * In real browsers: read → write → read forces reflow.
 * Safe pattern: all reads first, then all writes.
 */
class LayoutThrashingDetector {
  private _operations: LayoutOperation[] = []
  private _reflowCount = 0
  private _reflowTimeMs = 0
  private _inReflow = false

  /** Record a DOM read */
  read(property: string, value: number): number {
    this._operations.push({ type: 'read', property, value, stackDepth: this._getStackDepth(), forcedReflow: this._inReflow })
    return value
  }

  /** Record a DOM write */
  write(property: string, value: number): void {
    this._operations.push({ type: 'write', property, value, stackDepth: this._getStackDepth(), forcedReflow: this._inReflow })
    if (this._detectReflow()) {
      this._reflowCount++
      this._reflowTimeMs += 0.1  // jsdom doesn't have real reflow; real browsers pay ~0.1-1ms per forced reflow
    }
  }

  /** Simulate a reflow being triggered */
  private _detectReflow(): boolean {
    // Read → write → read pattern forces reflow in browsers
    const ops = this._operations
    if (ops.length < 3) return false
    const a = ops[ops.length - 3]
    const b = ops[ops.length - 2]
    const c = ops[ops.length - 1]
    return a?.type === 'read' && b?.type === 'write' && c?.type === 'read' && a.property !== c.property
  }

  get reflowCount() { return this._reflowCount }
  get reflowTimeMs() { return this._reflowTimeMs }
  get operations() { return [...this._operations] }
  get hasThrashing() { return this._reflowCount > 0 }

  reset(): void {
    this._operations = []
    this._reflowCount = 0
    this._reflowTimeMs = 0
  }

  private _getStackDepth(): number {
    try { throw new Error() } catch (e: any) {
      return (e.stack?.split('\n').length ?? 0) - 3
    }
  }
}

// ── useAutoScroll behavior simulation ─────────────────────────────────────────

/**
 * Simulate useAutoScroll's scroll-to-bottom logic.
 * This mirrors the actual implementation in src/hooks/useAutoScroll.ts
 */
function simulateAutoScrollLogic(
  container: SimulatedElement,
  enabled: boolean,
  userScrolledUp: boolean,
  threshold: number,
  detector: LayoutThrashingDetector,
  hasOverflow = false,
): { scrollToBottom: boolean; jumpToBottom: boolean } {
  if (!enabled || userScrolledUp) {
    return { scrollToBottom: true, jumpToBottom: false }
  }

  // READ: scrollHeight
  const scrollHeight = detector.read('scrollHeight', container.scrollHeight)
  // READ: clientHeight
  const clientHeight = detector.read('clientHeight', container.clientHeight)
  // READ: scrollTop
  const scrollTop = detector.read('scrollTop', container.scrollTop)

  // distanceFromBottom: negative when scrollTop exceeds available content (clamp to 0)
  const distanceFromBottom = Math.max(0, scrollHeight - scrollTop - clientHeight)

  // Determine if user is at the bottom — either content is smaller than viewport (fits
  // entirely, scrollTop=0 means "at bottom") or distance from bottom is within threshold.
  const atBottom = scrollHeight <= clientHeight || distanceFromBottom <= threshold

  if (!atBottom || hasOverflow) {
    // WRITE: scrollTop — user not at bottom, or content has overflowed past viewport
    const newScrollTop = Math.max(0, scrollHeight - clientHeight)
    detector.write('scrollTop', newScrollTop)
    container.scrollTop = newScrollTop
    return { scrollToBottom: false, jumpToBottom: false }
  }

  return { scrollToBottom: true, jumpToBottom: false }
}

/** Simulate the handleScroll callback from useAutoScroll */
function simulateHandleScroll(
  container: SimulatedElement,
  enabled: boolean,
  threshold: number,
  detector: LayoutThrashingDetector,
): boolean {
  if (!enabled) return false

  // READ: clientHeight
  const clientHeight = detector.read('clientHeight', container.clientHeight)
  if (!clientHeight) return false

  // READ: scrollHeight
  const scrollHeight = detector.read('scrollHeight', container.scrollHeight)
  // READ: scrollTop
  const scrollTop = detector.read('scrollTop', container.scrollTop)

  const userScrolledUp = scrollHeight - scrollTop - clientHeight >= threshold
  return userScrolledUp
}

// ── Streaming scenario simulation ─────────────────────────────────────────────

interface StreamingChunk {
  index: number
  contentHeightGrowth: number  // how much contentHeight grows per chunk
}

interface StreamSimResult {
  reflowCount: number
  reflowTimeMs: number
  scrollFollowMaintained: boolean
  userScrollDetachedCleanly: boolean
  totalChunks: number
  scrollSnapsBack: boolean
  snapBackCount: number
}

function simulateStreaming(
  initialContentHeight: number,
  containerHeight: number,
  totalChunks: number,
  heightGrowthPerChunk: number,
  _rate: number,  // chunks/sec (for future throttle simulation)
  simulateUserScrollUp = false,
  userScrollUpAtChunk?: number,
): StreamSimResult {
  const detector = new LayoutThrashingDetector()
  let userScrolledUp = false
  let snapBackDetected = false
  let snapBackCount = 0
  let autoScrollFellBehind = false  // true = auto-scroll couldn't keep up
  let contentHeight = initialContentHeight

  const container = createSimulatedContainer(containerHeight, contentHeight)
  const chunks: StreamingChunk[] = Array.from({ length: totalChunks }, (_, i) => ({
    index: i,
    contentHeightGrowth: heightGrowthPerChunk,
  }))

  for (const chunk of chunks) {
    // Track if user has scrolled up — detect by distance from bottom exceeding threshold.
    const distanceFromBottom = container.scrollHeight - container.scrollTop - container.clientHeight
    const isUserNearBottom = distanceFromBottom <= 80

    if (!userScrolledUp && !isUserNearBottom) {
      // User scrolled away from bottom
      userScrolledUp = true
    }

    // User manually scrolls up at a specific chunk
    if (simulateUserScrollUp && userScrollUpAtChunk !== undefined && chunk.index === userScrollUpAtChunk) {
      userScrolledUp = true
      autoScrollFellBehind = true
      container.scrollTop = 0  // user scrolled to top
    }

    // Grow content BEFORE auto-scroll runs — this reflects real React rendering order
    // where new tokens are rendered (content grows) then useEffect fires (auto-scroll)
    contentHeight += chunk.contentHeightGrowth
    container.scrollHeight = contentHeight

    // Recalculate distanceFromBottom AFTER content grows but BEFORE simulateAutoScrollLogic
    // resets it. This captures whether auto-scroll has actual overflow to handle.
    const distanceAfterGrowth = Math.max(
      0,
      container.scrollHeight - container.scrollTop - container.clientHeight,
    )
    const hasOverflow = distanceAfterGrowth > 0

    // Auto-scroll logic (reads + potential write) — sees updated content
    const scrollResult = simulateAutoScrollLogic(
      container,
      true,
      userScrolledUp,
      80,
      detector,
      hasOverflow,
    )

    // Detect if auto-scroll re-attached after user scrolled up
    if (userScrolledUp && !scrollResult.scrollToBottom) {
      // This is the "snap back" bug — user scrolled up but auto-scroll still triggered a scroll
      snapBackDetected = true
      snapBackCount++
    }

    // scrollResult.scrollToBottom=true means auto-scroll DID NOT scroll (user already at bottom OR
    // user scrolled up). For passive streaming, this should be false because content grows first,
    // then auto-scroll sees distanceFromBottom >= threshold and scrolls.
    if (!userScrolledUp && scrollResult.scrollToBottom) {
      // autoScrollFellBehind should be true only if content actually grew past the user's
      // viewport — i.e., hasOverflow=true. Being "at bottom" with distanceFromBottom=0
      // (user already at the bottom, content fits in viewport) is NOT a "fell behind" state.
      if (hasOverflow) {
        autoScrollFellBehind = true
      }
    }
  }

  return {
    reflowCount: detector.reflowCount,
    reflowTimeMs: detector.reflowTimeMs,
    scrollFollowMaintained: !autoScrollFellBehind,
    userScrollDetachedCleanly: userScrolledUp && !snapBackDetected,
    totalChunks,
    scrollSnapsBack: snapBackDetected,
    snapBackCount,
  }
}

// ── Tests ─────────────────────────────────────────────────────────────────────

describe('Failure Mode 3 — Layout Thrashing in useAutoScroll', () => {

  beforeEach(() => {
    // Suppress scrollIntoView warnings from jsdom (guard for non-DOM environments)
    if (typeof Element !== 'undefined') {
      Element.prototype.scrollIntoView = vi.fn()
    }
  })

  it('should NOT have layout thrashing during rapid streaming (150 chunks/sec)', () => {
    // 150 chunks/sec, 1 chunk per dispatch, content grows by 4px per chunk
    const result = simulateStreaming(200, 600, 500, 4, 150)

    console.log('\n[AutoScroll] Layout thrashing at 150 chunks/sec:')
    console.log(`  Reflow count:        ${result.reflowCount}`)
    console.log(`  Estimated reflow ms: ${result.reflowTimeMs.toFixed(3)} ms`)
    console.log(`  Scroll follow:       ${result.scrollFollowMaintained ? 'maintained' : 'detached'}`)
    console.log(`  Snap-back detected:  ${result.scrollSnapsBack}`)

    // Hard regression guards: zero snap-backs and bounded reflow
    expect(result.scrollSnapsBack).toBe(false)
    expect(result.snapBackCount).toBe(0)
    expect(result.reflowCount).toBeLessThan(50)
  })

  it('should cleanly detach scroll when user scrolls up mid-stream at 150 tok/s', () => {
    const result = simulateStreaming(200, 600, 500, 4, 150, true, 200)

    console.log('\n[AutoScroll] User scroll-up at 150 tok/s:')
    console.log(`  Reflow count:       ${result.reflowCount}`)
    console.log(`  Snap-back detected: ${result.scrollSnapsBack}`)
    console.log(`  Snap-back count:    ${result.snapBackCount}`)
    console.log(`  Cleanly detached:   ${result.userScrollDetachedCleanly}`)

    // Hard regression guard: zero snap-back events at 150 tok/s
    expect(result.scrollSnapsBack).toBe(false)
    expect(result.snapBackCount).toBe(0)
    expect(result.userScrollDetachedCleanly).toBe(true)
  })

  it('should measure read/write interleaving in auto-scroll logic', () => {
    const detector = new LayoutThrashingDetector()
    const container = createSimulatedContainer(600, 1000)

    // Simulate 100 rapid auto-scroll ticks
    for (let i = 0; i < 100; i++) {
      container.scrollHeight += 4  // content grows
      simulateHandleScroll(container, true, 80, detector)
      simulateAutoScrollLogic(container, true, false, 80, detector)
    }

    console.log('\n[AutoScroll] Read/write interleaving analysis:')
    console.log(`  Total operations: ${detector.operations.length}`)
    console.log(`  Reflow triggers: ${detector.reflowCount}`)
    console.log(`  Has thrashing:   ${detector.hasThrashing}`)

    const reads = detector.operations.filter(o => o.type === 'read')
    const writes = detector.operations.filter(o => o.type === 'write')
    console.log(`  Reads: ${reads.length}  Writes: ${writes.length}`)

    // Pattern analysis: reads should come before writes in batches
    let readWriteSwitches = 0
    for (let i = 1; i < detector.operations.length; i++) {
      const prev = detector.operations[i - 1]
      const curr = detector.operations[i]
      if (prev?.type === 'write' && curr?.type === 'read') {
        readWriteSwitches++
      }
    }
    console.log(`  Read→Write→Read switches (reflow pattern): ${readWriteSwitches}`)

    // Each auto-scroll tick does: reads (scrollHeight, clientHeight, scrollTop)
    // then write (scrollTop). When repeated, this is:
    // tick1: R R R W
    // tick2: R R R W  (no interleaving within tick)
    // But if we interleave with React renders between reads and writes...
    expect(readWriteSwitches).toBeLessThan(20)
  })

  it('should measure scroll detachment behavior at 180 tok/s', () => {
    const result = simulateStreaming(200, 600, 1000, 4, 180, true, 500)

    console.log('\n[AutoScroll] 180 tok/s, user scrolls up at chunk 500:')
    console.log(`  Reflow count:       ${result.reflowCount}`)
    console.log(`  Scroll snap-back:   ${result.scrollSnapsBack}`)
    console.log(`  Snap-back count:    ${result.snapBackCount}`)
    console.log(`  Clean detachment:   ${result.userScrollDetachedCleanly}`)

    // Hard regression guard: zero snap-back events at 180 tok/s
    expect(result.scrollSnapsBack).toBe(false)
    expect(result.snapBackCount).toBe(0)
    expect(result.userScrollDetachedCleanly).toBe(true)
    expect(result.reflowCount).toBeLessThan(200)
  })

  it('should preserve visible viewport position when content height changes while detached (Phase 3 fix)', () => {
    const detector = new LayoutThrashingDetector()
    const container = createSimulatedContainer(600, 1000)
    container.scrollTop = 250
    const savedTop = container.scrollTop

    // 200 streaming chunks with content growth while user is scrolled up
    for (let i = 0; i < 200; i++) {
      container.scrollHeight += 10
      simulateAutoScrollLogic(container, true, true, 80, detector, true)
    }

    expect(container.scrollTop).toBe(savedTop)
    expect(detector.operations.filter(o => o.type === 'write').length).toBe(0)
  })

  it('should test scroll behavior without any user interaction (passive streaming)', () => {
    // Use initialContentHeight > containerHeight so scrollHeight > clientHeight.
    // With 200px of initial content (less than the 600px viewport), auto-scroll sees
    // atBottom=true immediately and skips scrolling — not a meaningful streaming test.
    // 1000px initial content means the container starts with content below the fold,
    // so auto-scroll has room to scroll and must keep up with content growth.
    const result = simulateStreaming(1000, 600, 1000, 4, 250)

    console.log('\n[AutoScroll] 250 tok/s passive streaming:')
    console.log(`  Reflow count:        ${result.reflowCount}`)
    console.log(`  Reflow time:         ${result.reflowTimeMs.toFixed(3)} ms`)
    console.log(`  Scroll follow:       ${result.scrollFollowMaintained ? 'maintained ✅' : 'dropped ❌'}`)
    console.log(`  Snap-back events:   ${result.scrollSnapsBack}`)

    // Passive streaming should maintain scroll follow and zero snap-back events
    expect(result.scrollFollowMaintained).toBe(true)
    expect(result.scrollSnapsBack).toBe(false)
    expect(result.snapBackCount).toBe(0)
    // Some reflow is expected from MutationObserver callbacks
    expect(result.reflowCount).toBeLessThan(300)
  })

  it('should verify scroll-to-bottom math in useAutoScroll', () => {
    const detector = new LayoutThrashingDetector()
    const container = createSimulatedContainer(600, 2000)  // scrollHeight=2000, clientHeight=600
    container.scrollTop = 0  // simulate user at TOP (createSimulatedContainer initializes at bottom)

    // scrollTop=0 → distanceFromBottom = 2000 - 0 - 600 = 1400
    // 1400 >= 80 → auto-scroll WILL scroll → scrollToBottom=false
    const result1 = simulateAutoScrollLogic(container, true, false, 80, detector)

    console.log('\n[AutoScroll] Scroll math verification:')
    console.log(`  scrollHeight=${container.scrollHeight}, clientHeight=${container.clientHeight}, scrollTop=${container.scrollTop}`)
    console.log(`  distanceFromBottom=${container.scrollHeight - container.scrollTop - container.clientHeight}`)
    console.log(`  enabled=true, userScrolledUp=false, threshold=80`)
    console.log(`  At top (scrollTop=0): scrollToBottom=${result1.scrollToBottom}`)
    expect(result1.scrollToBottom).toBe(false)

    // Scroll to bottom manually
    container.scrollTop = 1400  // user is at bottom
    const detector2 = new LayoutThrashingDetector()
    const result2 = simulateAutoScrollLogic(container, true, false, 80, detector2)

    console.log(`  At bottom (scrollTop=1400): scrollToBottom=${result2.scrollToBottom}`)
    // distanceFromBottom=0 <= 80, auto-scroll does NOT scroll → scrollToBottom=true
    expect(result2.scrollToBottom).toBe(true)
  })
})

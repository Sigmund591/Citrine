// Citrine Web UI — ChunkBatcher unit tests
// Covers Phase 1 of the v0.6.5 roadmap: chunk batching & allocation churn.

import { describe, it, expect, vi, afterEach } from 'vitest'
import { ChunkBatcher, type ChunkBatcherScheduler } from '../src/hooks/chunkBatcher'
import type { ServerEvent } from '../src/types'

type ChunkEvent = Extract<ServerEvent, { type: 'chunk' }>

/** Manual scheduler: frames and timers only run when the test advances them. */
function makeManualScheduler() {
  let nextFrameId = 1
  const frames = new Map<number, () => void>()
  const timers: { id: ReturnType<typeof setTimeout>; cb: () => void }[] = []

  const scheduler: ChunkBatcherScheduler = {
    requestFrame: (cb) => {
      const id = nextFrameId++
      frames.set(id, cb)
      return id
    },
    cancelFrame: (id) => {
      frames.delete(id)
    },
    setTimer: (cb, ms) => {
      const id = setTimeout(cb, ms)
      timers.push({ id, cb })
      return id
    },
    clearTimer: (id) => {
      clearTimeout(id)
      const idx = timers.findIndex((t) => t.id === id)
      if (idx !== -1) timers.splice(idx, 1)
    },
  }

  return {
    scheduler,
    runFrame: () => {
      const cbs = [...frames.values()]
      frames.clear()
      cbs.forEach((cb) => cb())
    },
    get pendingFrames() {
      return frames.size
    },
  }
}

function makeBatcher(maxDelayMs = 50) {
  const flushed: ChunkEvent[] = []
  const manual = makeManualScheduler()
  const batcher = new ChunkBatcher((e) => flushed.push(e), maxDelayMs, manual.scheduler)
  return { batcher, flushed, manual }
}

afterEach(() => {
  vi.useRealTimers()
})

describe('ChunkBatcher', () => {
  it('concatenates multiple chunks into a single flush', () => {
    const { batcher, flushed, manual } = makeBatcher()

    batcher.push({ type: 'chunk', text: 'Hello', seq: 2 })
    batcher.push({ type: 'chunk', text: ', ', seq: 3 })
    batcher.push({ type: 'chunk', text: 'world', seq: 4 })

    expect(flushed).toHaveLength(0)
    expect(batcher.pending).toBe(true)
    expect(batcher.pendingLength).toBe(12)

    manual.runFrame()

    expect(flushed).toHaveLength(1)
    expect(flushed[0]).toEqual({ type: 'chunk', text: 'Hello, world', seq: 4 })
    expect(batcher.pending).toBe(false)
  })

  it('flushes via rAF before the fallback timer', () => {
    vi.useFakeTimers()
    const { batcher, flushed, manual } = makeBatcher()

    batcher.push({ type: 'chunk', text: 'x', seq: 2 })
    manual.runFrame()

    expect(flushed).toHaveLength(1)
    // The fallback timer must be cancelled — advancing past it flushes nothing more.
    vi.advanceTimersByTime(100)
    expect(flushed).toHaveLength(1)
  })

  it('flushes via the timeout when rAF never fires (backgrounded tab)', () => {
    vi.useFakeTimers()
    const { batcher, flushed, manual } = makeBatcher(50)

    batcher.push({ type: 'chunk', text: 'abc', seq: 2 })
    batcher.push({ type: 'chunk', text: 'def', seq: 3 })

    expect(manual.pendingFrames).toBe(1)
    // rAF is throttled away in a background tab; only the timer runs.
    vi.advanceTimersByTime(50)

    expect(flushed).toHaveLength(1)
    expect(flushed[0].text).toBe('abcdef')
    expect(manual.pendingFrames).toBe(0)
  })

  it('flush() before a non-chunk event preserves ordering and empties the buffer', () => {
    const { batcher, flushed } = makeBatcher()

    batcher.push({ type: 'chunk', text: 'partial', seq: 2 })
    batcher.flush() // useSocket does this before dispatching block_end etc.
    batcher.push({ type: 'chunk', text: 'next', seq: 4 })
    batcher.flush()

    expect(flushed.map((e) => e.text)).toEqual(['partial', 'next'])
    expect(flushed.map((e) => e.seq)).toEqual([2, 4])
  })

  it('keeps the highest seq from the buffered chunks', () => {
    const { batcher, flushed, manual } = makeBatcher()

    batcher.push({ type: 'chunk', text: 'a', seq: 10 })
    batcher.push({ type: 'chunk', text: 'b' }) // no seq
    batcher.push({ type: 'chunk', text: 'c', seq: 12 })
    manual.runFrame()

    expect(flushed[0].seq).toBe(12)
  })

  it('omits seq when no buffered chunk carried one', () => {
    const { batcher, flushed, manual } = makeBatcher()

    batcher.push({ type: 'chunk', text: 'a' })
    batcher.push({ type: 'chunk', text: 'b' })
    manual.runFrame()

    expect(flushed[0]).toEqual({ type: 'chunk', text: 'ab' })
    expect('seq' in flushed[0]).toBe(false)
  })

  it('flush() on an empty buffer is a no-op', () => {
    const { batcher, flushed } = makeBatcher()

    batcher.flush()
    expect(flushed).toHaveLength(0)
    expect(batcher.pending).toBe(false)
  })

  it('discard() drops the pending buffer without flushing (abort path)', () => {
    vi.useFakeTimers()
    const { batcher, flushed, manual } = makeBatcher()

    batcher.push({ type: 'chunk', text: 'abort me', seq: 2 })
    expect(batcher.pending).toBe(true)

    batcher.discard()

    expect(batcher.pending).toBe(false)
    expect(batcher.pendingLength).toBe(0)
    expect(manual.pendingFrames).toBe(0)

    manual.runFrame()
    vi.advanceTimersByTime(100)
    expect(flushed).toHaveLength(0)
  })

  it('schedules at most one pending flush while buffered', () => {
    const { batcher, manual } = makeBatcher()

    batcher.push({ type: 'chunk', text: 'a' })
    batcher.push({ type: 'chunk', text: 'b' })
    batcher.push({ type: 'chunk', text: 'c' })

    expect(manual.pendingFrames).toBe(1)
  })

  it('resumes batching after a flush (next chunk schedules a new flush)', () => {
    const { batcher, flushed, manual } = makeBatcher()

    batcher.push({ type: 'chunk', text: 'one', seq: 2 })
    manual.runFrame()
    batcher.push({ type: 'chunk', text: 'two', seq: 3 })
    manual.runFrame()

    expect(flushed.map((e) => e.text)).toEqual(['one', 'two'])
  })

  it('limits dispatch rate to frame rate under sustained 200 tok/s load', () => {
    vi.useFakeTimers()
    const { batcher, flushed, manual } = makeBatcher()

    // 200 chunks arriving within a single 16.6ms frame (worst case: 1-char chunks at 200 tok/s = 5ms apart,
    // so ~4/frame; 200/frame simulates an extreme burst)
    for (let i = 0; i < 200; i++) {
      batcher.push({ type: 'chunk', text: 'x', seq: i + 2 })
    }
    manual.runFrame()

    expect(flushed).toHaveLength(1)
    expect(flushed[0].text).toHaveLength(200)
    expect(flushed[0].seq).toBe(201)
  })
})

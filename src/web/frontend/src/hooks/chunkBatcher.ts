// Citrine Web UI — Chunk Batcher
// Purpose: Single source of truth for streaming WebSocket chunk delivery into sessionReducer.
// Owns: buffering of streaming `chunk` events and frame-aligned flush scheduling.
// Does NOT own: WebSocket lifecycle (useSocket.ts) or state updates (reducer.ts).
//
// At 120–250+ tok/s the server emits one `chunk` event per token. Dispatching
// each one straight into the reducer rebuilds turns[]/blocks[] per token and
// re-renders the timeline per token. This batcher concatenates chunk text and
// flushes at most once per animation frame (or after `maxDelayMs`, whichever
// comes first — the timeout covers backgrounded tabs where rAF never fires).

import type { ServerEvent } from '../types'

type ChunkEvent = Extract<ServerEvent, { type: 'chunk' }>

export interface ChunkBatcherScheduler {
  requestFrame: (cb: () => void) => number
  cancelFrame: (id: number) => void
  setTimer: (cb: () => void, ms: number) => ReturnType<typeof setTimeout>
  clearTimer: (id: ReturnType<typeof setTimeout>) => void
}

const browserScheduler: ChunkBatcherScheduler = {
  requestFrame: (cb) => requestAnimationFrame(cb),
  cancelFrame: (id) => cancelAnimationFrame(id),
  setTimer: (cb, ms) => setTimeout(cb, ms),
  clearTimer: (id) => clearTimeout(id),
}

export class ChunkBatcher {
  private buffer = ''
  private lastSeq: number | undefined
  private frameId: number | null = null
  private timerId: ReturnType<typeof setTimeout> | null = null

  constructor(
    private readonly onFlush: (event: ChunkEvent) => void,
    private readonly maxDelayMs = 50,
    private readonly scheduler: ChunkBatcherScheduler = browserScheduler,
  ) {}

  /** Buffer one chunk. Schedules a flush if none is pending. */
  push(event: ChunkEvent): void {
    this.buffer += event.text
    if (event.seq !== undefined) this.lastSeq = event.seq
    this.schedule()
  }

  /** Flush immediately. No-op when the buffer is empty. */
  flush(): void {
    this.cancelSchedule()
    if (this.buffer.length === 0) return
    const text = this.buffer
    const seq = this.lastSeq
    this.buffer = ''
    this.lastSeq = undefined
    this.onFlush(seq !== undefined ? { type: 'chunk', text, seq } : { type: 'chunk', text })
  }

  /** Drop the pending buffer without flushing (abort / disconnect path). */
  discard(): void {
    this.cancelSchedule()
    this.buffer = ''
    this.lastSeq = undefined
  }

  get pending(): boolean {
    return this.buffer.length > 0
  }

  get pendingLength(): number {
    return this.buffer.length
  }

  private readonly handleFlush = (): void => {
    this.flush()
  }

  private schedule(): void {
    if (this.frameId !== null || this.timerId !== null) return
    this.frameId = this.scheduler.requestFrame(this.handleFlush)
    this.timerId = this.scheduler.setTimer(this.handleFlush, this.maxDelayMs)
  }

  private cancelSchedule(): void {
    if (this.frameId !== null) {
      this.scheduler.cancelFrame(this.frameId)
      this.frameId = null
    }
    if (this.timerId !== null) {
      this.scheduler.clearTimer(this.timerId)
      this.timerId = null
    }
  }
}

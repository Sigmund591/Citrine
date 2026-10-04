// Citrine Web UI — Stream Benchmark Harness
// ─────────────────────────────────────────────────────────────────────────────
// Produces a headless diagnostic report covering 5 high-throughput failure modes
// for LLM streams at 120–250+ tokens/sec.
//
// Run from the frontend directory:
//   node --experimental-vm-modules node_modules/vitest/vitest.mjs run tests/browser/stream-benchmark.ts
//
// Or (recommended):
//   npm run test -- tests/browser/stream-benchmark.ts
//
// The harness is also importable from browser tests via:
//   import { createMockWebSocketServer, TOKEN_RATES, CHUNK_SIZES, ... } from './stream-benchmark'
// ─────────────────────────────────────────────────────────────────────────────

import type { ServerEvent } from '../../src/types'
import { initialState, sessionReducer } from '../../src/reducer'

// ── Token-rate constants ────────────────────────────────────────────────────────

export const TOKEN_RATES = {
  LOW: 100,      // tokens/sec — within 60 FPS frame budget (≈16.6 ms/chunk)
  MEDIUM: 180,   // tokens/sec — borderline; every render must be ≤5.5 ms
  HIGH: 250,     // tokens/sec — every render must be ≤4 ms
  EXTREME: 400,  // tokens/sec — stress test only; expect significant frame loss
  FLASH: 750,    // tokens/sec — Gemini Flash sustained throughput (≈1.33 ms/chunk)
  LPU: 1000,     // tokens/sec — Groq/Cerebras LPU sustained throughput (≈1.0 ms/chunk)
} as const

export const CHUNK_SIZES = {
  SINGLE: 1,     // 1 char — max dispatch frequency
  TYPICAL: 4,    // ~4 chars — realistic for sub-word tokenizers (GPT-4, Claude)
  WORD: 8,       // ~8 chars — word-boundary tokenizers (Llama, Mistral)
  PARAGRAPH: 16, // 16 chars — rare but possible
} as const

// ── Mock WebSocket Server ──────────────────────────────────────────────────────

export interface MockWSServerOptions {
  rate: number            // tokens/sec
  chunkSize: number       // chars per chunk
  totalTokens: number     // how many tokens to generate
  sessionId?: string
  model?: string
}

export interface ServerEventLog {
  event: ServerEvent
  serverTimestamp: number  // Date.now() at emission
  clientTimestamp: number  // Date.now() at delivery
}

export class MockWSServer {
  private _dispatch: (events: ServerEvent[]) => void
  private _sessionId: string
  private _model: string
  private _timer: ReturnType<typeof setTimeout> | null = null
  private _abortController: AbortController | null = null

  /** Ring buffer of all emitted events with timestamps */
  public eventLog: ServerEventLog[] = []
  public emittedCount = 0
  public intervalMs: number

  constructor(dispatch: (events: ServerEvent[]) => void, sessionId = 'bench-session', model = 'groq/llama-3.3-70b') {
    this._dispatch = dispatch
    this._sessionId = sessionId
    this._model = model
    this.intervalMs = 0
  }

  /** Fire a session_init before streaming begins */
  start(): void {
    this._dispatch([{
      type: 'session_init',
      session_id: this._sessionId,
      model: this._model,
      backend: 'groq',
      seq: 0,
      commands: [],
      memory: { index_lines: 0, user_lines: 0, docs_count: 0 },
      tools: ['read', 'write', 'bash', 'grep'],
      skills: ['session-recall', 'code-intelligence'],
      is_busy: false,
      turns: [{
        turnNumber: 1,
        userMessage: 'Benchmark prompt — ' + new Date().toISOString(),
        workGroup: { blocks: [], finalized: false },
        response: null,
      }],
    }])
  }

  /**
   * Begin streaming `totalTokens` characters at `rate` chars/sec, sending
   * chunks of `chunkSize` characters every interval.
   */
  stream({ rate, chunkSize, totalTokens }: Omit<MockWSServerOptions, 'sessionId' | 'model'>): void {
    this.intervalMs = (chunkSize / rate) * 1000
    let remaining = totalTokens
    let seq = 1
    let blockStarted = false
    const abort = new AbortController()
    this._abortController = abort

    const tick = (_lastTick: number) => {
      if (remaining <= 0 || abort.signal.aborted) {
        // Emit block_end + turn_response
        this._dispatch([{ type: 'block_end', seq: seq++ }])
        this._dispatch([{
          type: 'turn_response',
          content: 'Benchmark response',
          title: 'Response',
          next_steps: [],
          seq: seq++,
        }])
        this._dispatch([{ type: 'turn_complete', seq: seq++ }])
        return
      }

      const now = Date.now()
      const text = 'x'.repeat(Math.min(chunkSize, remaining))
      remaining -= text.length
      this.emittedCount++

      if (!blockStarted) {
        this._dispatch([{ type: 'block_start', title: 'Citrine', kind: 'agent', style: 'block', seq }])
        blockStarted = true
      }

      const event: ServerEvent = { type: 'chunk', text, seq: seq++ }
      this.eventLog.push({
        event,
        serverTimestamp: now,
        clientTimestamp: 0, // set by consumer
      })
      this._dispatch([event])

      const delay = this.intervalMs
      this._timer = setTimeout(() => tick(Date.now()), delay)
    }

    this._timer = setTimeout(() => tick(Date.now()), this.intervalMs)
  }

  abort(): void {
    this._abortController?.abort()
    if (this._timer !== null) {
      clearTimeout(this._timer)
      this._timer = null
    }
  }

  get totalEmitted() { return this.emittedCount }
}

// ── Markdown content generators ────────────────────────────────────────────────

const MULTI_CODE = [
  '```python\nx = 1\n```',
  '```bash\necho hi\n```',
  '```typescript\nconst f = () => 42\n```',
]

const GFM_TABLE = `| Column A | Column B | Column C |
|----------|----------|----------|
| Cell 1   | Cell 2   | Cell 3   |
`

/** Return a Markdown string of approximately `targetChars` characters. */
export function buildMarkdownContent(targetChars: number, includeCode = true, includeTable = false): string {
  const lines: string[] = []
  const paragraph = 'This is a sample paragraph with some text content. '
  const table = GFM_TABLE + '\n\n'

  let chars = 0
  let codeIndex = 0

  while (chars < targetChars) {
    const chunk =
      includeTable && lines.length % 7 === 0
        ? table
        : includeCode && lines.length % 4 === 0
          ? MULTI_CODE[codeIndex++ % MULTI_CODE.length] + '\n\n'
          : paragraph

    lines.push(chunk)
    chars += chunk.length
  }

  return lines.slice(0, Math.ceil(lines.length * 0.9)).join('') // trim slight overage
}

// ── Benchmark runner ───────────────────────────────────────────────────────────

export interface RenderMetrics {
  avgMs: number
  p50Ms: number
  p90Ms: number
  p99Ms: number
  maxMs: number
  count: number
}

export interface FPSMetrics {
  avgFPS: number
  droppedFrames: number   // frames where rAF delta > 33ms (i.e., < 30 FPS)
  totalFrames: number
  targetFPS: number
}

export interface MemoryMetrics {
  allocatedBytes: number
  allocationsPerSec: number
  gcPauseMs: number
  peakHeapMB: number
}

export interface BenchmarkResult {
  label: string
  rate: number
  chunkSize: number
  totalTokens: number
  durationMs: number
  renderMetrics: RenderMetrics
  fpsMetrics: FPSMetrics
  memoryMetrics: MemoryMetrics
  passes: boolean
  verdict: 'PASS' | 'WARN' | 'FAIL'
}

export interface ChunkTiming {
  tokenIndex: number
  dispatchMs: number
  renderMs: number
  domUpdateMs: number
}

export class BenchmarkRunner {
  private _reducerTimings: { dispatchMs: number; reducerMs: number }[] = []
  private _frameTimings: number[] = []          // rAF deltas in ms
  private _memorySnapshots: { heapMB: number; ts: number }[] = []
  private _chunkTimings: ChunkTiming[] = []
  private _lastMemoryCheck = 0
  private _rafId: number | null = null
  private _lastFrameTime = 0
  private _frameCount = 0

  constructor() {
    void this._readHeapMB()
  }

  // ── Timing primitives ────────────────────────────────────────────────────────

  private _readHeapMB(): number {
    if (typeof performance !== 'undefined' && 'memory' in performance) {
      return (performance as any).memory.usedJSHeapSize / 1_048_576
    }
    return 0
  }

  /** Snapshot JS heap — called at ~10 Hz to track allocation rate */
  snapshotMemory(): void {
    const now = performance.now()
    if (now - this._lastMemoryCheck < 100) return
    this._lastMemoryCheck = now
    this._memorySnapshots.push({ heapMB: this._readHeapMB(), ts: now })
  }

  /** Simulate a full render pass through the reducer and return its duration */
  measureReducer(event: ServerEvent): number {
    let state = initialState
    // First inject a minimal session so reducer has a current turn
    state = sessionReducer(state, {
      type: 'SERVER_EVENT',
      event: {
        type: 'session_init',
        session_id: 'bench',
        model: 'bench',
        seq: 0,
        commands: [],
        turns: [{ turnNumber: 1, userMessage: 'bench', workGroup: { blocks: [], finalized: false }, response: null }],
      },
    })
    // Now measure only the reducer call with the event
    const t0 = performance.now()
    state = sessionReducer(state, { type: 'SERVER_EVENT', event })
    return performance.now() - t0
  }

  /** Simulate dispatch + reducer for a batch of events */
  measureReducerBatch(events: ServerEvent[]): number {
    let state = initialState
    const t0 = performance.now()
    for (const event of events) {
      state = sessionReducer(state, { type: 'SERVER_EVENT', event })
    }
    return performance.now() - t0
  }

  /** Track a single chunk event's timing through dispatch → render */
  trackChunk(dispatchMs: number, renderMs: number, domUpdateMs: number, tokenIndex: number): void {
    this._chunkTimings.push({ tokenIndex, dispatchMs, renderMs, domUpdateMs })
    this.snapshotMemory()
  }

  /** Start rAF frame-rate tracking */
  startFrameTracking(): void {
    this._frameTimings = []
    this._lastFrameTime = performance.now()
    this._frameCount = 0

    const loop = (now: number) => {
      const delta = now - this._lastFrameTime
      this._frameTimings.push(delta)
      this._lastFrameTime = now
      this._frameCount++
      this._rafId = requestAnimationFrame(loop)
    }
    this._rafId = requestAnimationFrame(loop)
  }

  stopFrameTracking(): void {
    if (this._rafId !== null) {
      cancelAnimationFrame(this._rafId)
      this._rafId = null
    }
  }

  // ── Aggregate computation ────────────────────────────────────────────────────

  private _percentile(sorted: number[], p: number): number {
    if (sorted.length === 0) return 0
    const idx = Math.ceil((p / 100) * sorted.length) - 1
    return sorted[Math.max(0, Math.min(idx, sorted.length - 1))]
  }

  computeRenderMetrics(): RenderMetrics {
    const durations = this._chunkTimings.map(c => c.renderMs)
    const sorted = [...durations].sort((a, b) => a - b)
    return {
      avgMs: durations.length ? durations.reduce((a, b) => a + b, 0) / durations.length : 0,
      p50Ms: this._percentile(sorted, 50),
      p90Ms: this._percentile(sorted, 90),
      p99Ms: this._percentile(sorted, 99),
      maxMs: sorted[sorted.length - 1] ?? 0,
      count: durations.length,
    }
  }

  computeFPSMetrics(targetFPS = 60): FPSMetrics {
    const deltas = this._frameTimings
    const droppedFrames = deltas.filter(d => d > 33.33).length  // < 30 FPS
    const avgFPS = deltas.length
      ? deltas.reduce((a, b) => a + b, 0) / deltas.length
      : 16.67
    return {
      avgFPS: Math.round((1 / avgFPS) * 1000),
      droppedFrames,
      totalFrames: deltas.length,
      targetFPS,
    }
  }

  computeMemoryMetrics(): MemoryMetrics {
    const snapshots = this._memorySnapshots
    if (snapshots.length < 2) {
      return { allocatedBytes: 0, allocationsPerSec: 0, gcPauseMs: 0, peakHeapMB: this._readHeapMB() }
    }
    const deltaHeap = snapshots[snapshots.length - 1].heapMB - (snapshots[0]?.heapMB ?? 0)
    const durationSec = (snapshots[snapshots.length - 1].ts - snapshots[0].ts) / 1000
    return {
      allocatedBytes: Math.round(deltaHeap * 1_048_576),
      allocationsPerSec: durationSec > 0 ? Math.round(deltaHeap / durationSec) : 0,
      gcPauseMs: 0, // Requires PerformanceObserver GC entries in real browser
      peakHeapMB: Math.max(...snapshots.map(s => s.heapMB)),
    }
  }

  computeChunkTimingMetrics(): { avgDispatchMs: number; avgRenderMs: number; avgDomMs: number } {
    if (this._chunkTimings.length === 0) {
      return { avgDispatchMs: 0, avgRenderMs: 0, avgDomMs: 0 }
    }
    const sum = this._chunkTimings.reduce(
      (acc, c) => ({
        avgDispatchMs: acc.avgDispatchMs + c.dispatchMs,
        avgRenderMs: acc.avgRenderMs + c.renderMs,
        avgDomMs: acc.avgDomMs + c.domUpdateMs,
      }),
      { avgDispatchMs: 0, avgRenderMs: 0, avgDomMs: 0 },
    )
    const n = this._chunkTimings.length
    return {
      avgDispatchMs: sum.avgDispatchMs / n,
      avgRenderMs: sum.avgRenderMs / n,
      avgDomMs: sum.avgDomMs / n,
    }
  }

  reset(): void {
    this._reducerTimings = []
    this._frameTimings = []
    this._memorySnapshots = []
    this._chunkTimings = []
    this._lastMemoryCheck = 0
  }

  get reducerTimings() { return this._reducerTimings }
  get frameTimings() { return this._frameTimings }
  get chunkTimings() { return this._chunkTimings }
  get memorySnapshots() { return this._memorySnapshots }
}

// ── Benchmark presets ─────────────────────────────────────────────────────────

export interface BenchmarkPreset {
  label: string
  rate: number
  chunkSize: number
  totalTokens: number
  passesOn?: (r: BenchmarkResult) => boolean
}

export const BENCHMARK_PRESETS: BenchmarkPreset[] = [
  {
    label: 'Low rate — 100 tok/s, single-char chunks',
    rate: TOKEN_RATES.LOW,
    chunkSize: CHUNK_SIZES.SINGLE,
    totalTokens: 500,
  },
  {
    label: 'Medium rate — 180 tok/s, typical chunks',
    rate: TOKEN_RATES.MEDIUM,
    chunkSize: CHUNK_SIZES.TYPICAL,
    totalTokens: 1500,
  },
  {
    label: 'High rate — 250 tok/s, single-char chunks',
    rate: TOKEN_RATES.HIGH,
    chunkSize: CHUNK_SIZES.SINGLE,
    totalTokens: 1500,
  },
  {
    label: 'Stress — 400 tok/s, single-char chunks',
    rate: TOKEN_RATES.EXTREME,
    chunkSize: CHUNK_SIZES.SINGLE,
    totalTokens: 2000,
  },
  {
    label: 'Markdown heavy — 180 tok/s, paragraph chunks',
    rate: TOKEN_RATES.MEDIUM,
    chunkSize: CHUNK_SIZES.PARAGRAPH,
    totalTokens: 2500,
  },
  {
    label: 'Frontier Flash — 750 tok/s, typical chunks (Gemini Flash)',
    rate: TOKEN_RATES.FLASH,
    chunkSize: CHUNK_SIZES.TYPICAL,
    totalTokens: 3000,
  },
  {
    label: 'Frontier LPU — 1000 tok/s, typical chunks (Groq / Cerebras)',
    rate: TOKEN_RATES.LPU,
    chunkSize: CHUNK_SIZES.TYPICAL,
    totalTokens: 4000,
  },
]

// ── Report formatter ─────────────────────────────────────────────────────────

export function formatBenchmarkResult(result: BenchmarkResult): string {
  const { label, rate, chunkSize, totalTokens, durationMs, renderMetrics, fpsMetrics, memoryMetrics, verdict } = result

  const divider = '─'.repeat(70)
  const pass = verdict === 'PASS' ? '✅' : verdict === 'WARN' ? '⚠️' : '❌'

  let out = [
    divider,
    `${pass} ${label}`,
    `  Rate:       ${rate} tok/s  |  Chunk: ${chunkSize} chars  |  Total: ${totalTokens} tokens`,
    `  Duration:   ${(durationMs / 1000).toFixed(1)}s  |  Verdict: ${verdict}`,
    divider,
    '  Render duration per chunk:',
    `    avg:  ${renderMetrics.avgMs.toFixed(2)} ms   p50: ${renderMetrics.p50Ms.toFixed(2)} ms`,
    `    p90:  ${renderMetrics.p90Ms.toFixed(2)} ms   p99: ${renderMetrics.p99Ms.toFixed(2)} ms`,
    `    max:  ${renderMetrics.maxMs.toFixed(2)} ms   count: ${renderMetrics.count}`,
    divider,
    '  FPS:',
    `    avg FPS: ${fpsMetrics.avgFPS}   target: ${fpsMetrics.targetFPS} FPS`,
    `    Dropped frames (< 30 FPS): ${fpsMetrics.droppedFrames} / ${fpsMetrics.totalFrames} total`,
    divider,
    '  Memory:',
    `    Heap delta:     ${(memoryMetrics.allocatedBytes / 1024).toFixed(1)} KB`,
    `    Allocations/s:  ${memoryMetrics.allocationsPerSec} KB/s`,
    `    Peak heap:      ${memoryMetrics.peakHeapMB.toFixed(1)} MB`,
    divider,
  ]

  return out.join('\n')
}

export function formatSummaryTable(results: BenchmarkResult[]): string {
  const header = [
    'Rate (tok/s)',
    'Chunk',
    'Tokens',
    'Avg Render',
    'P99 Render',
    'Avg FPS',
    'Dropped',
    'Heap Δ',
    'Verdict',
  ].map(h => h.padEnd(12)).join('')

  const divider = '─'.repeat(header.length)

  const rows = results.map(r => [
    String(r.rate).padEnd(12),
    String(r.chunkSize).padEnd(12),
    String(r.totalTokens).padEnd(12),
    `${r.renderMetrics.avgMs.toFixed(1)}ms`.padEnd(12),
    `${r.renderMetrics.p99Ms.toFixed(1)}ms`.padEnd(12),
    String(r.fpsMetrics.avgFPS).padEnd(12),
    String(r.fpsMetrics.droppedFrames).padEnd(12),
    `${(r.memoryMetrics.allocatedBytes / 1024).toFixed(0)}KB`.padEnd(12),
    r.verdict.padEnd(12),
  ].join(''))

  return [divider, header, divider, ...rows, divider].join('\n')
}

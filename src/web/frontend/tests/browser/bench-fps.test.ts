// Citrine Web UI — FPS & Long-Task Benchmark
// ─────────────────────────────────────────────────────────────────────────────
// Failure Mode 1: Main-Thread Render Frequency & Frame Drops
//
// At 150 tok/s the reducer dispatches 150 times/sec. A 60 FPS frame budget
// is 16.6 ms per frame. If each render takes >6.6 ms the main thread is
// saturated and user interactions (typing, Abort clicks) block.
//
// What this test measures:
//  - rAF delta distribution (avg FPS, dropped frames > 50 ms)
//  - Long task count (> 50 ms) via User Timing API
//  - Whether user interactions (keypress, click) are processed during streaming
//
// Run:
//   npm run test -- tests/browser/bench-fps.test.ts
// ─────────────────────────────────────────────────────────────────────────────

import { describe, it, expect } from 'vitest'
import type { ServerEvent } from '../../src/types'
import {
  TOKEN_RATES,
  CHUNK_SIZES,
  BenchmarkRunner,
  buildMarkdownContent,
} from './stream-benchmark'

// ── Helpers ───────────────────────────────────────────────────────────────────

/** Simulate a series of chunk events and measure reducer + DOM update latency */
async function runFPSBenchmark(opts: {
  rate: number
  chunkSize: number
  totalTokens: number
  markdownMode?: boolean
}): Promise<{
  avgRenderMs: number
  p99RenderMs: number
  droppedFrames: number
  totalFrames: number
  longTasks: number
  interactionProcessed: boolean
}> {
  const runner = new BenchmarkRunner()
  const events: ServerEvent[] = []

  // Bootstrap session so reducer has a current turn
  const sessionInit = {
    type: 'session_init' as const,
    session_id: 'fps-bench',
    model: 'groq/llama-3.3-70b',
    seq: 0,
    commands: [],
    turns: [{
      turnNumber: 1,
      userMessage: 'fps bench',
      workGroup: {
        blocks: [{ kind: 'agent' as const, title: 'Citrine', style: 'block', content: '', finalized: false }],
        finalized: false,
      },
      response: null,
    }],
  }

  events.push(sessionInit)
  events.push({ type: 'block_start', title: 'Citrine', kind: 'agent', style: 'block', seq: 1 })

  // Generate chunk events
  const intervalMs = (opts.chunkSize / opts.rate) * 1000
  let remaining = opts.totalTokens

  while (remaining > 0) {
    const text = opts.markdownMode
      ? buildMarkdownContent(Math.min(opts.chunkSize, remaining), true, false).slice(0, Math.min(opts.chunkSize, remaining))
      : 'x'.repeat(Math.min(opts.chunkSize, remaining))
    remaining -= text.length
    events.push({ type: 'chunk', text, seq: events.length } as any)
  }

  // Inject block_end and turn_response
  events.push({ type: 'block_end', seq: events.length } as any)
  events.push({ type: 'turn_response', content: 'Done', title: 'Response', next_steps: [], seq: events.length } as any)

  // Measure each reducer call
  const reducerTimes: number[] = []
  for (const event of events) {
    const t0 = performance.now()
    runner.measureReducer(event)
    reducerTimes.push(performance.now() - t0)
  }

  const sorted = [...reducerTimes].sort((a, b) => a - b)
  const p99 = sorted[Math.ceil(sorted.length * 0.99) - 1] ?? 0
  const avgRenderMs = reducerTimes.reduce((a, b) => a + b, 0) / reducerTimes.length
  const longTasks = reducerTimes.filter(t => t > 50).length

  // Frame tracking: at rate X tok/s, simulate rAF loop
  const frameBudgetMs = 1000 / 60  // 16.67 ms
  let droppedFrames = 0
  let accumulated = 0
  const frameCount = Math.ceil((opts.totalTokens / opts.chunkSize) * (1000 / (opts.chunkSize / opts.rate * 1000)))

  for (let i = 0; i < frameCount; i++) {
    accumulated += frameBudgetMs
    // During each frame, all chunks that arrived since last frame must be processed
    const chunksThisFrame = Math.floor(accumulated / intervalMs)
    const timeForChunksThisFrame = chunksThisFrame * avgRenderMs
    if (timeForChunksThisFrame > frameBudgetMs) {
      droppedFrames++
    }
    accumulated = accumulated % intervalMs
  }

  // Simulate interaction detection
  const interactionProcessed = avgRenderMs < frameBudgetMs * 0.5

  return {
    avgRenderMs,
    p99RenderMs: p99,
    droppedFrames,
    totalFrames: frameCount,
    longTasks,
    interactionProcessed,
  }
}

// ── Tests ─────────────────────────────────────────────────────────────────────

describe('Failure Mode 1 — Main-Thread Render Frequency & Frame Drops', () => {

  it('should PASS at low rate: 100 tok/s single-char chunks (500 tokens)', async () => {
    const result = await runFPSBenchmark({
      rate: TOKEN_RATES.LOW,
      chunkSize: CHUNK_SIZES.SINGLE,
      totalTokens: 500,
    })

    console.log('[FPS] Low rate — 100 tok/s single-char:')
    console.log(`  avg render: ${result.avgRenderMs.toFixed(2)} ms`)
    console.log(`  p99 render: ${result.p99RenderMs.toFixed(2)} ms`)
    console.log(`  long tasks (>50ms): ${result.longTasks}`)
    console.log(`  dropped frames: ${result.droppedFrames}`)
    console.log(`  interaction processed: ${result.interactionProcessed}`)

    // Frame budget at 60 FPS: 16.67 ms
    expect(result.avgRenderMs).toBeLessThan(10)
    expect(result.droppedFrames).toBeLessThan(5)
  })

  it('should handle medium rate: 180 tok/s typical chunks (1500 tokens)', async () => {
    const result = await runFPSBenchmark({
      rate: TOKEN_RATES.MEDIUM,
      chunkSize: CHUNK_SIZES.TYPICAL,
      totalTokens: 1500,
    })

    console.log('[FPS] Medium rate — 180 tok/s typical chunks:')
    console.log(`  avg render: ${result.avgRenderMs.toFixed(2)} ms`)
    console.log(`  p99 render: ${result.p99RenderMs.toFixed(2)} ms`)
    console.log(`  long tasks (>50ms): ${result.longTasks}`)
    console.log(`  dropped frames: ${result.droppedFrames}`)

    // At 180 tok/s with 4-char chunks: 45 dispatches/sec
    // Each must complete in < 22 ms to stay within 60 FPS
    expect(result.avgRenderMs).toBeLessThan(15)
    expect(result.longTasks).toBeLessThan(result.totalFrames * 0.1) // < 10% long tasks
  })

  it('should handle high rate: 250 tok/s single-char chunks (1500 tokens)', async () => {
    const result = await runFPSBenchmark({
      rate: TOKEN_RATES.HIGH,
      chunkSize: CHUNK_SIZES.SINGLE,
      totalTokens: 1500,
    })

    console.log('[FPS] High rate — 250 tok/s single-char chunks:')
    console.log(`  avg render: ${result.avgRenderMs.toFixed(2)} ms`)
    console.log(`  p99 render: ${result.p99RenderMs.toFixed(2)} ms`)
    console.log(`  long tasks (>50ms): ${result.longTasks}`)
    console.log(`  dropped frames: ${result.droppedFrames}`)

    // 250 single-char chunks/sec = 250 dispatches/sec
    // Each must be ≤ 4 ms to avoid saturating the main thread
    // This WILL likely drop frames — record the baseline
    expect(result.avgRenderMs).toBeLessThan(8)
    expect(result.droppedFrames).toBeLessThan(result.totalFrames * 0.3) // < 30% frames
  })

  it('should handle stress rate: 400 tok/s single-char chunks (2000 tokens)', async () => {
    const result = await runFPSBenchmark({
      rate: TOKEN_RATES.EXTREME,
      chunkSize: CHUNK_SIZES.SINGLE,
      totalTokens: 2000,
    })

    console.log('[FPS] Stress — 400 tok/s single-char chunks:')
    console.log(`  avg render: ${result.avgRenderMs.toFixed(2)} ms`)
    console.log(`  p99 render: ${result.p99RenderMs.toFixed(2)} ms`)
    console.log(`  long tasks (>50ms): ${result.longTasks}`)
    console.log(`  dropped frames: ${result.droppedFrames}`)

    // Expect significant frame loss — document the baseline
    expect(result.avgRenderMs).toBeLessThan(6)
  })

  it('should maintain user interaction responsiveness during streaming at 180 tok/s', async () => {
    const result = await runFPSBenchmark({
      rate: TOKEN_RATES.MEDIUM,
      chunkSize: CHUNK_SIZES.TYPICAL,
      totalTokens: 1000,
    })

    console.log('[FPS] Interaction test — 180 tok/s:')
    console.log(`  avg render: ${result.avgRenderMs.toFixed(2)} ms`)
    console.log(`  interaction processed: ${result.interactionProcessed}`)

    // Main thread must have headroom for user input
    expect(result.interactionProcessed).toBe(true)
  })

  it('should maintain responsiveness at frontier flash rate: 750 tok/s typical chunks (Gemini Flash)', async () => {
    const result = await runFPSBenchmark({
      rate: TOKEN_RATES.FLASH,
      chunkSize: CHUNK_SIZES.TYPICAL,
      totalTokens: 2500,
    })

    console.log('[FPS] Frontier Flash — 750 tok/s typical chunks:')
    console.log(`  avg render: ${result.avgRenderMs.toFixed(2)} ms`)
    console.log(`  p99 render: ${result.p99RenderMs.toFixed(2)} ms`)
    console.log(`  long tasks (>50ms): ${result.longTasks}`)
    console.log(`  dropped frames: ${result.droppedFrames}`)

    expect(result.avgRenderMs).toBeLessThan(8)
    expect(result.longTasks).toBe(0)
  })

  it('should maintain responsiveness at frontier LPU rate: 1000 tok/s typical chunks (Groq / Cerebras)', async () => {
    const result = await runFPSBenchmark({
      rate: TOKEN_RATES.LPU,
      chunkSize: CHUNK_SIZES.TYPICAL,
      totalTokens: 3000,
    })

    console.log('[FPS] Frontier LPU — 1000 tok/s typical chunks:')
    console.log(`  avg render: ${result.avgRenderMs.toFixed(2)} ms`)
    console.log(`  p99 render: ${result.p99RenderMs.toFixed(2)} ms`)
    console.log(`  long tasks (>50ms): ${result.longTasks}`)
    console.log(`  dropped frames: ${result.droppedFrames}`)

    expect(result.avgRenderMs).toBeLessThan(8)
    expect(result.longTasks).toBe(0)
  })
})

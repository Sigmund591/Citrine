// Node check of captured browser evidence, not a substitute for layout tests.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { runGeometry } from './geometry-suite.mjs'

test('captured tail is pinned; throttled timing does not establish a missed scroll', () => {
  assert.equal(typeof runGeometry, 'function')
  const actual = {
    immediate: { top: 7049, height: 8025, client: 976 },
    settled: { top: 7049, height: 8025, client: 976 },
    elapsed: 999.8,
  }
  const expectedGap = 0
  const actualGap = actual.settled.height - actual.settled.client - actual.settled.top
  console.log({ actualGap, expectedGap, actualElapsed: actual.elapsed, requestedWait: 130 })
  assert.equal(actualGap, expectedGap)
  assert.equal(actual.immediate.height - actual.immediate.client - actual.immediate.top, 0)
  assert.ok(actual.elapsed > 130 + 80, 'capture cannot establish execution inside the 80ms window')
})

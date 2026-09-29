// Reusable Playwright workload. No geometry mocks, timer mocks, backend or LLM.
// Imported by run-geometry.mjs; also runnable with VS Code's browser page object.
export async function runGeometry(page, filter = '') {
  const base = 'http://127.0.0.1:5177/tests/browser/geometry.html'
  const results = []
  const errors = []
  const mockInfo = route => route.fulfill({ status: 200, contentType: 'application/json', body: 'null' })
  // DashboardBanner mounts during clear/load; never contact a backend.
  await page.route('**/api/system/info', mockInfo)
  const onError = error => errors.push(String(error))
  const onConsole = message => { if (message.type() === 'error') errors.push(message.text()) }
  page.on('pageerror', onError)
  page.on('console', onConsole)
  page.setDefaultTimeout(2500)
  const selectors = { thought: '#thought pre', tool: '#tool pre', outer: '#timeline > div' }
  const wait = () => page.waitForTimeout(180) // let the real 80ms trailing timer + paint settle
  const geometry = target => page.locator(selectors[target]).evaluate(el => ({
    top: el.scrollTop, height: el.scrollHeight, client: el.clientHeight,
    gap: el.scrollHeight - el.clientHeight - el.scrollTop,
  }))
  const check = (ok, label, data) => { if (!ok) throw new Error(`${label}: ${JSON.stringify(data)}`) }
  const pinned = (g, label) => check(g.client > 0 && g.height > g.client && Math.abs(g.gap) <= 1, label, g)
  const same = (a, b, label) => check(Math.abs(a.top - b.top) <= 1, label, { before: a, after: b })
  const grow = (target, count = 5) => page.evaluate(({ target, count }) => window.geometry.grow(target, count), { target, count })
  const reset = async target => {
    await page.setViewportSize({ width: 1280, height: 1000 })
    await page.goto(base)
    await page.locator('#thought pre').waitFor()
    if (target === 'tool') {
      await page.locator('#tool button[data-state]').evaluate(el => el.click())
      await page.getByRole('button', { name: 'Execution Output', exact: true }).evaluate(el => el.click())
    }
    await wait()
  }
  const pause = async target => {
    const box = await page.locator(selectors[target]).boundingBox()
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
    await page.mouse.wheel(0, -450)
    await wait()
    const g = await geometry(target)
    check(g.gap >= 100 && g.top > 0, 'real wheel pauses inside overflowing content', g)
    return g
  }
  const near = async (target, gap) => {
    // Real browser scroll event and native geometry, not a synthetic event.
    await page.locator(selectors[target]).evaluate((el, gap) => { el.scrollTop = el.scrollHeight - el.clientHeight - gap }, gap)
    await wait()
    return geometry(target)
  }
  const test = async (name, target, run) => {
    if (!name.includes(filter)) return
    const evidence = {}
    try { await reset(target); await run(evidence); results.push({ name, pass: true, evidence }) }
    catch (error) { results.push({ name, pass: false, evidence, error: String(error) }) }
  }
  for (const target of ['thought', 'tool', 'outer']) {
    await test(`${target}: pinned partial stream + narrower viewport`, target, async e => {
      e.before = await geometry(target); pinned(e.before, 'initial pin')
      await grow(target); await wait()
      e.stream = await geometry(target); pinned(e.stream, 'partial content stays pinned')
      await page.setViewportSize({ width: 900, height: 850 }); await wait()
      e.resize = await geometry(target); pinned(e.resize, 'viewport reflow stays pinned')
      check(e.resize.height > e.stream.height, 'resize genuinely rewrapped content', e)
    })
    await test(`${target}: wheel pause + growth + resize + near-bottom resume`, target, async e => {
      e.paused = await pause(target)
      await grow(target); await wait(); e.grown = await geometry(target)
      same(e.paused, e.grown, 'growth preserves paused top')
      await page.setViewportSize({ width: 1280, height: 850 }); await wait()
      e.resized = await geometry(target); same(e.paused, e.resized, 'height resize preserves paused top')
      await page.setViewportSize({ width: 900, height: 850 }); await wait()
      e.reflow = await geometry(target)
      // Chromium scroll anchoring can change outer scrollTop when markdown wraps.
      // It must remain paused, not jump to the tail, and later growth must not follow.
      check(e.reflow.gap > 100, 'width reflow remains away from tail', e.reflow)
      await grow(target); await wait(); e.reflowGrowth = await geometry(target)
      same(e.reflow, e.reflowGrowth, 'growth after reflow stays paused')
      const threshold = target === 'outer' ? 80 : 35
      e.outside = await near(target, threshold + 1)
      await grow(target); await wait(); e.stillPaused = await geometry(target)
      same(e.outside, e.stillPaused, 'outside threshold stays paused')
      e.near = await near(target, threshold - 1)
      await grow(target); await wait(); e.resumed = await geometry(target)
      pinned(e.resumed, 'inside threshold resumes follow')
    })
  }
  for (const target of ['thought', 'tool']) {
    for (const paused of [true, false]) {
      await test(`${target}: ${paused ? 'paused' : 'pinned'} collapse/grow/reopen`, target, async e => {
        e.before = paused ? await pause(target) : await geometry(target)
        const toggle = page.locator(`#${target} button[data-state]`)
        await toggle.evaluate(el => el.click()); await wait(); await grow(target); await wait()
        await toggle.evaluate(el => el.click()); await wait(); e.after = await geometry(target)
        if (paused) same(e.before, e.after, 'reopen restores paused top')
        else pinned(e.after, 'reopen restores pin')
      })
    }
  }
  for (const paused of [true, false]) {
    await test(`tool: ${paused ? 'paused' : 'pinned'} output/diff/grow/output`, 'tool', async e => {
      e.before = paused ? await pause('tool') : await geometry('tool')
      await page.getByRole('button', { name: /^Diff \(/ }).evaluate(el => el.click()); await wait()
      await grow('tool'); await wait()
      await page.getByRole('button', { name: 'Execution Output', exact: true }).evaluate(el => el.click()); await wait()
      e.after = await geometry('tool')
      if (paused) same(e.before, e.after, 'tab restores paused top')
      else pinned(e.after, 'tab restores pin')
    })
  }
  await test('outer: 80ms trailing timer catches final chunk', 'outer', async e => {
    e.timing = await page.evaluate(async () => {
      const el = document.querySelector('#timeline > div')
      const read = () => ({ top: el.scrollTop, height: el.scrollHeight, client: el.clientHeight, gap: el.scrollHeight - el.clientHeight - el.scrollTop })
      window.geometry.grow('outer', 1)
      await new Promise(resolve => setTimeout(resolve, 20))
      const beforeLast = read(), time = performance.now()
      window.geometry.grow('outer', 1)
      const immediate = read()
      await new Promise(resolve => setTimeout(resolve, 130))
      return { beforeLast, immediate, settled: read(), elapsed: performance.now() - time }
    })
    check(e.timing.immediate.gap > 1, 'final chunk actually entered trailing window', e.timing)
    pinned(e.timing.settled, 'last chunk caught without subsequent update')
  })
  for (const delay of [0, 180]) {
    await test(`outer: session clear/load resets follow (${delay}ms gap)`, 'outer', async e => {
      e.before = await pause('outer')
      await page.evaluate(async delay => {
        window.geometry.clear()
        if (delay) await new Promise(resolve => setTimeout(resolve, delay))
        window.geometry.navigate()
      }, delay)
      await wait(); e.after = await geometry('outer'); pinned(e.after, 'new session resets follow')
    })
  }
  page.off('pageerror', onError)
  page.off('console', onConsole)
  await page.unroute('**/api/system/info', mockInfo)
  return { browser: await page.evaluate(() => navigator.userAgent), errors, passed: results.filter(r => r.pass).length, total: results.length, results }
}

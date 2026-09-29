// Run with Vite listening on 127.0.0.1:5177 and Playwright available to Node.
import { runGeometry } from './geometry-suite.mjs'
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({ headless: true })
try {
  const page = await browser.newPage()
  const result = await runGeometry(page)
  console.log(JSON.stringify(result, null, 2))
  process.exitCode = result.passed === result.total && result.errors.length === 0 ? 0 : 1
} finally {
  await browser.close()
}

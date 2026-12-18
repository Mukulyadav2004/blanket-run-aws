// Takes docs/screenshots/*.png against `make local` and `make web`, and fails if anything looks broken:
// a console error, a sideways scroll, or a story that does not reach its end.
import { mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright'

const APP = process.env.APP_URL ?? 'http://localhost:5173'
const OUT = process.env.OUT ?? fileURLToPath(new URL('../../docs/screenshots', import.meta.url))
const SIZES = [
  { width: 390, height: 844 },
  { width: 1280, height: 800 },
]
const problems = []

async function open(browser, viewport, actor) {
  const page = await browser.newPage({ viewport, deviceScaleFactor: viewport.width < 600 ? 2 : 1 })
  page.on('console', (m) => m.type() === 'error' && problems.push(`${viewport.width}: ${m.text()}`))
  page.on('pageerror', (error) => problems.push(`${viewport.width}: ${error}`))
  await page.goto(`${APP}/?as=${actor}`)
  return page
}

async function shoot(page, name, whole = true) {
  const viewport = page.viewportSize()
  if (whole) {
    await page.evaluate(() => window.scrollTo(0, 0))
    // A taller window instead of fullPage, so the tab bar stays at the bottom.
    const height = await page.evaluate(() => document.documentElement.scrollHeight)
    await page.setViewportSize({ ...viewport, height: Math.max(height, viewport.height) })
  }
  const map = page.locator('.leaflet-tile-loaded').first()
  if (await page.locator('.leaflet-container').count()) await map.waitFor({ timeout: 10_000 }).catch(() => undefined)
  await page.waitForTimeout(700) // let transitions and the last map tiles settle
  const sideways = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  if (sideways > 0) problems.push(`${viewport.width}: ${name} scrolls sideways by ${sideways}px`)
  await page.screenshot({ path: `${OUT}/${name}-${viewport.width}.png` })
  await page.setViewportSize(viewport)
}

async function views(browser, size) {
  const page = await open(browser, size, 'judge')
  const coldWave = page.getByRole('switch', { name: 'Simulate a cold-wave night' })
  await coldWave.click()
  await page.getByText('(simulated cold wave)').waitFor()
  await page.evaluate(() => window.scrollTo(0, 0)) // the banner is what changes
  await shoot(page, 'cold-night', false)
  await coldWave.click()
  await page.getByText('(simulated cold wave)').waitFor({ state: 'detached' })
  await page.getByRole('button', { name: 'Run the storm' }).click()
  await page.getByText('double taps caught').waitFor()
  await page.getByRole('button', { name: /as Rohit/ }).click()
  await page.getByText('Waiting for Rohit').waitFor()
  await page.getByRole('button', { name: /Municipal van/ }).click()
  await page.getByRole('button', { name: 'Answer as Maya' }).waitFor()
  await shoot(page, 'judge-console')
  await page.locator('select').selectOption('vol:maya')
  await page.getByRole('button', { name: 'Yes, take them there' }).waitFor()
  await shoot(page, 'volunteer')
  await page.locator('select').selectOption('desk:b')
  await page.getByRole('button', { name: 'Need met' }).first().waitFor()
  await shoot(page, 'shelter-desk')
  await page.close()
}

/** One tap on a fresh session, and nothing else. */
async function story(browser, size) {
  const page = await open(browser, size, 'vol:maya')
  const bar = page.getByRole('region', { name: 'The story' })
  await page.getByRole('button', { name: 'Play the whole story' }).click()
  await bar.getByText('Rohit claims').waitFor({ timeout: 40_000 })
  await shoot(page, 'story-step-2', false)
  await bar.getByText('gets one question').waitFor({ timeout: 150_000 })
  await shoot(page, 'story-step-4', false)
  await bar.getByText('reaches Swargate').waitFor({ timeout: 40_000 })
  await page.getByRole('heading', { name: 'Delivering to Swargate' }).waitFor()
  await shoot(page, 'story-step-5', false)
  await bar.getByRole('button', { name: 'Play again' }).waitFor({ timeout: 30_000 })
  const tally = await page.getByRole('region', { name: 'Tonight so far' }).locator('dl > div').allInnerTexts()
  for (const [index, wanted] of [[0, '15'], [1, '35'], [2, '15'], [3, '15']]) {
    if (tally[index].split('\n').find((line) => /^\d+$/.test(line)) !== wanted) problems.push(`${size.width}: tally ${tally}`)
  }
  await shoot(page, 'story-end')
  await page.close()
}

await mkdir(OUT, { recursive: true })
const browser = await chromium.launch()
const note = (reason) => problems.push(String(reason))
await Promise.all(SIZES.flatMap((size) => [views(browser, size).catch(note), story(browser, size).catch(note)]))
await browser.close()
console.log(problems.length ? problems.join('\n') : `All good. Screenshots are in ${OUT}`)
process.exitCode = problems.length ? 1 : 0

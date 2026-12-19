import { useSession } from '../lib/session'

/** How cold it gets tonight. On a Code Frost night it is the brightest thing on the page, because it is why we are here. */
export function FrostBanner() {
  const { city, low_c, code_frost, simulated } = useSession().board.weather
  const known = low_c !== null
  let title = `Tonight’s low in ${city}`
  let detail = 'No Code Frost. It starts when the night falls to 10 °C or below.'
  if (simulated) {
    title = `Code Frost in ${city} tonight (simulated cold wave)`
    detail = known ? `The real forecast for tonight is ${low_c} °C.` : 'The real forecast is unavailable right now.'
  } else if (code_frost) {
    title = `Code Frost in ${city} tonight`
    detail = 'A night outside is dangerous.'
  } else if (!known) {
    title = 'Weather unavailable'
    detail = `We can’t read the forecast for ${city} right now, so Code Frost is off.`
  }
  return (
    <section id="weather" aria-label="Tonight’s weather" className={code_frost ? 'bg-paper text-night' : 'border-b border-line bg-rise'}>
      <div className="mx-auto flex max-w-6xl items-center gap-4 px-4 py-2.5 sm:gap-5 sm:py-3">
        {known && (
          <p className="text-4xl leading-none font-bold whitespace-nowrap tabular-nums sm:text-5xl">{low_c} °C</p>
        )}
        <div className="flex-1 leading-tight">
          <p className="text-lg font-bold sm:text-2xl">{title}</p>
          <p className={known ? 'hidden sm:block' : ''}>{detail}</p>
          {known && <p className="sm:hidden">Code Frost: 10 °C or below</p>}
        </div>
        {known && (
          <a href="https://open-meteo.com/" className="text-sm underline underline-offset-4" rel="noreferrer" target="_blank">
            Open-Meteo
          </a>
        )}
      </div>
    </section>
  )
}

import { useSession } from '../lib/session'

/** How cold it gets tonight. On a Code Frost night it is the brightest thing on the page, because it is why we are here. */
export function FrostBanner() {
  const { city, low_c, code_frost } = useSession().board.weather
  const known = low_c !== null
  const title = !known ? 'Weather unavailable' : code_frost ? `Code Frost in ${city} tonight` : `Tonight’s low in ${city}`
  const detail = !known
    ? `We can’t read the forecast for ${city} right now, so Code Frost is off.`
    : code_frost
      ? 'A night outside is dangerous.'
      : 'No Code Frost. It starts when the night falls to 10 °C or below.'
  return (
    <section id="weather" aria-label="Tonight’s weather" className={code_frost ? 'bg-paper text-night' : 'border-b border-line bg-rise'}>
      <div className="mx-auto flex max-w-6xl items-center gap-4 px-4 py-2.5 sm:gap-5 sm:py-3">
        {known && (
          <p className="text-4xl leading-none font-bold whitespace-nowrap tabular-nums sm:text-5xl">{low_c} °C</p>
        )}
        <div className="flex-1 leading-tight">
          <p className="text-lg font-bold sm:text-2xl">{title}</p>
          <p className={known ? 'hidden sm:block' : ''}>{detail}</p>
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

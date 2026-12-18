import { useSession } from '../lib/session'

/** How cold it is tonight. On a Code Frost night it is the brightest thing on the page, because it is why we are here. */
export function FrostBanner() {
  const { weather } = useSession().board
  const frost = weather.code_frost
  return (
    <section id="weather" aria-label="Tonight’s weather" className={frost ? 'bg-paper text-night' : 'border-b border-rise'}>
      <div className="mx-auto flex max-w-6xl items-center gap-4 px-4 py-2.5 sm:gap-5 sm:py-3">
        <p className="text-4xl leading-none font-bold whitespace-nowrap tabular-nums sm:text-5xl">{weather.temp_c} °C</p>
        <p className="flex-1 leading-tight">
          <strong className="block text-lg sm:text-2xl">
            {frost ? `Code Frost in ${weather.city}` : `Tonight in ${weather.city}`}
          </strong>
          {frost && <span className="hidden sm:inline">A night outside is dangerous. Blankets go to critical shelters first.</span>}
        </p>
        {weather.simulated && (
          <span className="rounded-md border border-current px-2 py-0.5 text-sm whitespace-nowrap">SIMULATED</span>
        )}
      </div>
    </section>
  )
}

import type { ButtonHTMLAttributes, ReactNode } from 'react'

const BUTTON = {
  // Lamp is reserved for the one thing that is waiting for this person.
  needsYou: 'bg-lamp text-lamp-ink hover:bg-[#ffc87f] disabled:bg-rise disabled:text-mist',
  main: 'bg-paper text-night hover:bg-white disabled:bg-rise disabled:text-mist',
  quiet: 'border border-line text-paper hover:bg-rise disabled:text-mist',
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  look?: keyof typeof BUTTON
  busy?: boolean
}

export function Button({ look = 'main', busy = false, className = '', disabled, children, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      className={`min-h-12 rounded-[10px] px-4 py-2 font-semibold transition-colors ${BUTTON[look]} ${className}`}
      disabled={disabled || busy}
      aria-busy={busy}
      {...rest}
    >
      {busy ? 'One moment…' : children}
    </button>
  )
}

interface SwitchProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  on: boolean
  /** The id of the text that names it. */
  labelledBy: string
  busy?: boolean
}

/** An on/off setting. */
export function Switch({ on, labelledBy, busy = false, disabled, ...rest }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-labelledby={labelledBy}
      aria-busy={busy}
      disabled={disabled || busy}
      className="flex min-h-12 items-center gap-3 justify-self-start rounded-[10px] px-1 font-semibold"
      {...rest}
    >
      <span className={`flex h-7 w-12 rounded-full p-1 transition-colors ${on ? 'bg-paper' : 'bg-line'} ${busy ? 'animate-pulse' : ''}`}>
        <span className={`size-5 rounded-full transition-transform ${on ? 'translate-x-5 bg-night' : 'bg-mist'}`} />
      </span>
      <span className="w-16 text-left">{busy ? 'Saving…' : on ? 'On' : 'Off'}</span>
    </button>
  )
}

export function Tag({ children, lamp = false }: { children: ReactNode; lamp?: boolean }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-sm whitespace-nowrap ${
        lamp ? 'border-lamp text-lamp' : 'border-line text-mist'
      }`}
    >
      {children}
    </span>
  )
}

export const SimulatedTag = () => <Tag>SIMULATED</Tag>
export const StaleTag = () => <Tag lamp>Stale — verify</Tag>

export function Panel({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-box bg-dusk p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xl font-semibold">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  )
}

/** Feedback on something the person did, next to where they did it. */
export function Notice({ children, problem = false }: { children: ReactNode; problem?: boolean }) {
  return (
    <div
      role={problem ? 'alert' : 'status'}
      className={`rounded-[10px] px-3 py-2 ${problem ? 'border border-lamp text-paper' : 'bg-rise text-paper'}`}
    >
      {children}
    </div>
  )
}

/** Names the AWS service that does the work of a card. */
export function PoweredBy({ children }: { children: ReactNode }) {
  return <p className="mt-3 text-sm text-mist">{children}</p>
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="text-mist">{children}</p>
}

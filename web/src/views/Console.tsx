import { useState } from 'react'
import { AbandonedPickup, ColdNight, MunicipalVan, Settings } from '../components/Simulations'
import { EventLog } from '../components/EventLog'
import { StormPanel } from '../components/StormPanel'
import { Tally } from '../components/Tally'
import { HubStock } from '../components/HubStock'
import { readParam, writeParam } from '../lib/persona'
import { useSession } from '../lib/session'
import { LockContext, useLock } from '../lib/useAction'
import { Safety } from './Safety'

type Tab = 'controls' | 'safety'
const TABS: [Tab, string][] = [
  ['controls', 'Controls'],
  ['safety', 'Safety'],
]

export function Console() {
  const { playing } = useSession()
  const [chosen, setChosen] = useState<Tab>(() => (readParam('tab') === 'safety' ? 'safety' : 'controls'))
  const tab = playing ? 'controls' : chosen // the story shows what the controls do
  const lock = useLock(playing ? 'story' : null)
  return (
    <div className="grid gap-4 md:gap-6">
      <div>
        <h2 className="text-2xl font-semibold">Judge console</h2>
        <p className="text-mist">
          {playing
            ? 'The story is using these controls. They’re yours again when it ends, or when you stop it.'
            : 'Break things on purpose and watch the numbers stay right. This board is yours alone.'}
        </p>
      </div>
      <nav aria-label="Judge console" className="flex gap-1 border-b border-rise pb-2">
        {TABS.map(([name, label]) => (
          <button
            key={name}
            type="button"
            aria-current={tab === name ? 'page' : undefined}
            disabled={playing}
            onClick={() => {
              writeParam('tab', name)
              setChosen(name)
            }}
            className={`min-h-12 rounded-[10px] px-4 font-semibold ${tab === name ? 'bg-rise text-paper' : 'text-mist hover:text-paper'}`}
          >
            {label}
          </button>
        ))}
      </nav>
      <LockContext value={lock}>{tab === 'safety' ? <Safety /> : <Controls />}</LockContext>
    </div>
  )
}

function Controls() {
  return (
    <>
      <Tally />
      <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] md:items-start md:gap-6">
        <div className="grid gap-4">
          <StormPanel />
          <div className="grid gap-4 lg:grid-cols-2">
            <AbandonedPickup />
            <MunicipalVan />
          </div>
          <ColdNight />
          <Settings />
        </div>
        <div className="grid gap-4">
          <EventLog />
          <HubStock />
        </div>
      </div>
    </>
  )
}

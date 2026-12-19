import { useEffect } from 'react'
import { EarlierBanner } from './components/EarlierBanner'
import { ErrorBoundary } from './components/ErrorBoundary'
import { FrostBanner } from './components/FrostBanner'
import { Header, Tabs, knownActor } from './components/Header'
import { Story } from './components/Story'
import { Button } from './components/ui'
import { viewOf } from './lib/persona'
import { SessionProvider, useSession } from './lib/session'
import { Console } from './views/Console'
import { ShelterDesk } from './views/ShelterDesk'
import { Volunteer } from './views/Volunteer'

const VIEWS = { volunteer: Volunteer, desk: ShelterDesk, judge: Console }

export function App() {
  return (
    <ErrorBoundary what="Blanket Run">
      <SessionProvider
        loading={
          <FullPage title="Laying out tonight’s board…">
            <Button disabled>Loading…</Button>
          </FullPage>
        }
        failed={(message, retry) => (
          <FullPage title="We couldn’t open the board">
            <p className="mb-4 text-mist">{message}</p>
            <Button onClick={retry}>Try again</Button>
          </FullPage>
        )}
        missing={(startNew) => (
          <FullPage title="This board has been cleared away">
            <p className="mb-4 text-mist">Demo boards last two days. A new one takes a second.</p>
            <Button onClick={startNew}>Start a new board</Button>
          </FullPage>
        )}
      >
        <Page />
      </SessionProvider>
    </ErrorBoundary>
  )
}

function Page() {
  const { actor, setActor, board } = useSession()
  const known = knownActor(actor, board.volunteers, board.shelters)
  useEffect(() => {
    if (!known) setActor('vol:maya')
  }, [known, setActor])

  const View = VIEWS[viewOf(actor)]
  return (
    <div className="min-h-dvh pb-24 md:pb-10">
      <Header />
      <EarlierBanner />
      <FrostBanner />
      <Story />
      <main className="mx-auto max-w-6xl px-4 py-4 sm:py-6">
        <ErrorBoundary key={actor} what="This view">
          {known && <View />}
        </ErrorBoundary>
      </main>
      <div className="fixed inset-x-0 bottom-0 z-[1100] border-t border-rise bg-night p-1.5 md:hidden">
        <Tabs stretch />
      </div>
    </div>
  )
}

function FullPage({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center p-6 text-center" aria-live="polite">
      <div>
        <img src="/icon.svg" alt="" width="56" height="56" className="mx-auto mb-4" />
        <h1 className="mb-2 text-2xl font-semibold">{title}</h1>
        {children}
      </div>
    </main>
  )
}

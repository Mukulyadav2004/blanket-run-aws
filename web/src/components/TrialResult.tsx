import type { Trial } from '../lib/breakit'

/** What the server answered, word for word, and what that means. */
export function TrialResult({ trial: { held, verdict, calls } }: { trial: Trial }) {
  return (
    <div className="mt-4 grid gap-3">
      <p className="flex gap-2.5">
        <span aria-hidden="true" className={`font-bold ${held ? 'text-good' : 'text-bad'}`}>
          {held ? '✓' : '✗'}
        </span>
        <span>
          <span className="sr-only">{held ? 'It held: ' : 'Not as expected: '}</span>
          {verdict}
        </span>
      </p>
      {calls.map(({ request, reply }) => (
        <div key={request} className="min-w-0">
          <p className="text-sm break-words text-mist">{request}</p>
          <pre className="mt-1 max-h-56 overflow-auto rounded-[10px] bg-night px-3 py-2 text-sm break-words whitespace-pre-wrap">
            {`HTTP ${reply.status}${reply.replayed ? '\nX-Idempotent-Replay: true' : ''}\n${JSON.stringify(reply.body, null, 2)}`}
          </pre>
        </div>
      ))}
    </div>
  )
}

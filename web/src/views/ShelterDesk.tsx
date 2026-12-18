import { Panel } from '../components/ui'
import { shelterOf } from '../lib/persona'
import { useSession } from '../lib/session'
import { amount } from '../lib/words'

export function ShelterDesk() {
  const { board, actor } = useSession()
  return (
    <Panel title="What you need tonight">
      {board.needs
        .filter((n) => n.shelter_id === shelterOf(actor))
        .map((n) => (
          <p key={n.sku}>{amount(n.requested_qty, n.sku)}</p>
        ))}
    </Panel>
  )
}

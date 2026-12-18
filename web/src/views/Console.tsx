import { Panel } from '../components/ui'
import { useSession } from '../lib/session'
import { amount, hubName } from '../lib/words'

export function Console() {
  const { board } = useSession()
  return (
    <Panel title="Stock at the hubs">
      {board.stock.map((s) => (
        <p key={s.hub_id + s.sku}>
          {hubName(board, s.hub_id)}: {amount(s.available_qty, s.sku)} free
        </p>
      ))}
    </Panel>
  )
}

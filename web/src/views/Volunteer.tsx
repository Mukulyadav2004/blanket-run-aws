import { Empty, Panel } from '../components/ui'
import { useSession } from '../lib/session'
import { amount, shelterName } from '../lib/words'

export function Volunteer() {
  const { board, actor } = useSession()
  const mine = board.claims.filter((c) => c.volunteer_id === actor)
  return (
    <Panel title="Your deliveries">
      {mine.length === 0 && <Empty>Nothing yet.</Empty>}
      {mine.map((c) => (
        <p key={c.claim_id}>
          {amount(c.qty, c.sku)} for {shelterName(board, c.shelter_id)}
        </p>
      ))}
    </Panel>
  )
}

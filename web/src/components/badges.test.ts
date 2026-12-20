import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import type { Board, Claim, Reroute } from '../lib/types'
import { PersonaSelect } from './Header'
import { RerouteCard } from './RerouteCard'

const board = {
  volunteers: [{ id: 'vol:maya', name: 'Maya' }],
  shelters: [{ shelter_id: 'a', name: 'Shivajinagar' }, { shelter_id: 'b', name: 'Swargate' }],
} as Board
const nothing = () => undefined
const text = (html: string) => html.replace(/<!-- -->/g, '').replace(/<[^>]+>/g, '|')

test.each([
  ['GROQ', 'Message: Groq via Strands Agents'],
  ['BEDROCK_NOVA', 'Message: Bedrock Nova'],
  ['DETERMINISTIC_FALLBACK', 'Message: Rule-based fallback'],
] as const)('a proposal worded by %s says so', (decision_source, badge) => {
  const reroute = {
    from_shelter: 'a', to_shelter: 'b', sku: 'BLANKET_WOOL', qty: 15, detour_km: 1.2, decision_source, expires_at: '2026-12-20T06:05:00Z',
  } as Reroute
  const props = { board, reroute, claim: {} as Claim, now: 0, busy: null, onAccept: nothing, onDecline: nothing }
  expect(text(renderToStaticMarkup(createElement(RerouteCard, props)))).toContain(`|${badge}|`)
})

test('the role switcher says that personas are simulated', () => {
  const html = renderToStaticMarkup(createElement(PersonaSelect, { board, actor: 'vol:maya', setActor: nothing }))
  expect(text(html)).toContain('|Demo persona (SIMULATED)|')
})

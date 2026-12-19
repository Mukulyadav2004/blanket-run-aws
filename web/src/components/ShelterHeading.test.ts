import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { sheltersInNeed } from '../lib/board'
import type { Board, Need, Shelter } from '../lib/types'
import { ShelterHeading } from './ShelterHeading'

const NOW = Date.parse('2026-12-18T12:00:00Z')
const shelter = (id: string, score: number | null, more: Partial<Shelter> = {}) =>
  ({
    shelter_id: id, name: `Shelter ${id}`, severity: 'NORMAL', need_updated_at: '2026-12-18T11:00:00Z', score,
    distance_km_from_hub: score && 2, hub_name: score && 'Hub Alpha — Deccan collection point', best_pick_reason: null, ...more,
  }) as Shelter
const need = (id: string, open_qty: number) => ({ shelter_id: id, sku: 'BLANKET_WOOL', open_qty }) as Need
const cards = (board: Board) =>
  sheltersInNeed(board).map(({ shelter }) =>
    renderToStaticMarkup(createElement(ShelterHeading, { shelter, now: NOW })).replace(/<[^>]+>/g, '|').replace(/\|+/g, '|'),
  )

test('the cards are sorted by score, and only the top one is the best pick, with its reason', () => {
  const best = { severity: 'CRITICAL' as const, distance_km_from_hub: 2.9, best_pick_reason: 'Critical, worth 1.2 km more' }
  const board = {
    shelters: [shelter('none', null), shelter('far', 0.1), shelter('near', 0.4), shelter('best', 0.5, best)],
    needs: [need('none', 99), need('far', 50), need('near', 5), need('best', 1)],
  } as Board
  expect(cards(board)).toEqual([
    '|Shelter best|Best pick|Critical|2.9 km from Hub Alpha|Critical, worth 1.2 km more|',
    '|Shelter near|2.0 km from Hub Alpha|',
    '|Shelter far|2.0 km from Hub Alpha|',
    '|Shelter none|', // no score: the hub has nothing for it, so there is no trip to measure
  ])
})

test('a page newer than its API still lists the shelters, in the old order', () => {
  const old = (id: string, severity: Shelter['severity']) =>
    ({ shelter_id: id, name: id, severity, need_updated_at: '2026-12-18T11:00:00Z' }) as Shelter
  const board = { shelters: [old('a', 'NORMAL'), old('b', 'CRITICAL')], needs: [need('a', 9), need('b', 1)] } as Board
  expect(cards(board)).toEqual(['|b|Critical|', '|a|'])
})

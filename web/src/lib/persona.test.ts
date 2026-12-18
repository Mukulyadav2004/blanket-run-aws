import { expect, test } from 'vitest'
import { actorFrom } from './persona'

test.each(['judge', 'vol:maya', 'desk:a', 'desk:old-town-2'])('%s can be in the address', (actor) => {
  expect(actorFrom(actor)).toBe(actor)
})

test.each([null, '', 'desk:', 'vol:माया', 'vol:Maya', 'desk:a\nX-Other: 1', 'judge2', 'hub:alpha'])('%j becomes Maya', (param) => {
  expect(actorFrom(param)).toBe('vol:maya')
})

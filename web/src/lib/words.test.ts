import { expect, it } from 'vitest'
import { writtenBy } from './words'

it('names the author of a reroute question', () => {
  expect(writtenBy('BEDROCK_NOVA')).toBe('Written by Nova AI')
  expect(writtenBy('GROQ')).toBe('Written by AI (on Groq)')
  expect(writtenBy('DETERMINISTIC_FALLBACK')).toBe('Standard message')
})

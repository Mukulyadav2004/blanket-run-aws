import { expect, it } from 'vitest'
import { writtenBy } from './words'

it('says whether AI wrote a reroute question', () => {
  expect(writtenBy('BEDROCK_NOVA')).toBe('Written by AI')
  expect(writtenBy('GROQ')).toBe('Written by AI')
  expect(writtenBy('DETERMINISTIC_FALLBACK')).toBe('Standard message')
})

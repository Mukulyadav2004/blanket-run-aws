import { expect, it } from 'vitest'
import { writtenBy } from './words'

it('names the engine that wrote a reroute question', () => {
  expect(writtenBy('BEDROCK_NOVA')).toBe('Bedrock Nova')
  expect(writtenBy('GROQ')).toBe('Groq via Strands Agents')
  expect(writtenBy('DETERMINISTIC_FALLBACK')).toBe('Rule-based fallback')
})

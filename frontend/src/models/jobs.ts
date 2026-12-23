import type { Job, Mode } from '../api/api'

export const JOBS: { id: Job; label: string; about: string; builtin: string; modes: Mode[] }[] = [
  { id: 'embed', label: 'Embedding', about: 'Turns passages and queries into vectors.', builtin: 'Harrier', modes: ['builtin', 'http', 'openai'] },
  { id: 'rerank', label: 'Reranking', about: 'Puts the best passages first.', builtin: 'Qwen3', modes: ['builtin', 'http', 'off'] },
  { id: 'ocr', label: 'OCR', about: 'Reads images and scanned pages.', builtin: 'PaddleOCR', modes: ['builtin', 'http', 'openai', 'anthropic', 'off'] },
]
export type JobInfo = typeof JOBS[number]

export const MODES: Record<Mode, string> = {
  builtin: 'Built-in', http: 'LocalRouter or compatible', openai: 'OpenAI', anthropic: 'Anthropic', off: 'Off',
}
/** Needs an address or a key. */
export const isServer = (mode: Mode) => mode !== 'builtin' && mode !== 'off'
/** Has an address of its own and always needs a model name. */
export const isProvider = (mode: Mode) => mode === 'openai' || mode === 'anthropic'

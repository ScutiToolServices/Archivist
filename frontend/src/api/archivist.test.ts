import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import { NAV } from '../app.config'
import { createAppRouter, sessionEnded } from '../router'
import { archivistApi } from './archivist'

const PASSWORD = 'correct horse battery'
const server = vi.fn<(path: string, options: RequestInit) => { status: number; body: unknown }>()
const answer = (body: unknown, status = 200) => ({ status, body })

// jsdom has no AbortSignal.any; here the session signal is enough.
AbortSignal.any ??= ([first]) => first

beforeEach(() => {
  server.mockImplementation((path, { headers }) => path === 'admin/api/state' ? answer({ needs_setup: false })
    : (headers as Record<string, string>)['X-Admin-Password'] === PASSWORD ? answer({}) : answer({ error: 'Wrong password or setup code.' }, 401))
  vi.stubGlobal('fetch', async (path: string, options: RequestInit) => {
    const { status, body } = server(path, options)
    options.signal?.throwIfAborted()
    return new Response(JSON.stringify(body), { status })
  })
})
afterEach(() => { vi.unstubAllGlobals(); server.mockReset() })

test('a wrong password keeps the user signed out and does not count as a session that ended', async () => {
  const ended = vi.fn()
  const api = archivistApi(ended)
  await expect(api.signIn('wrong')).rejects.toThrow('Wrong password or setup code.')
  expect(await api.signedIn()).toBe(false)
  expect(ended).not.toHaveBeenCalled()
  await api.signIn(PASSWORD)
  expect(await api.signedIn()).toBe(true)
})

test('a file goes as raw bytes with its name in the address', async () => {
  const api = archivistApi(() => {})
  await api.signIn(PASSWORD)
  const file = new File(['x'], 'a & b.txt')
  await api.addFile('c/1', file)
  const [path, options] = server.mock.lastCall!
  expect(path).toBe('admin/api/library/collections/c%2F1/files?name=a+%26+b.txt')
  expect(options.body).toBe(file)
  expect(options.headers).toMatchObject({ 'Content-Type': 'application/octet-stream' })
})

test('a password that stopped working leads to login and back to the same page', async () => {
  const api = archivistApi(() => sessionEnded(router))
  const router = createAppRouter(api, createMemoryHistory())
  await router.push('/tokens')
  expect(router.currentRoute.value.fullPath).toBe('/login?next=/tokens')
  await api.signIn(PASSWORD)
  await router.push('/tokens')
  expect(router.currentRoute.value.path).toBe('/tokens')
  server.mockReturnValueOnce(answer({ error: 'Wrong password or setup code.' }, 401))
  await expect(api.listTokens()).rejects.toThrow('Wrong password')
  await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/login?next=/tokens'))
  expect(await api.signedIn()).toBe(false)
})

test('every navigation item has a page', () => {
  const router = createAppRouter(archivistApi(() => {}), createMemoryHistory())
  for (const { to } of NAV) expect(router.resolve(to).name, to).not.toBe('not-found')
})

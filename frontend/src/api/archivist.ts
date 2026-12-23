import type { Api, Collection, Doc, SearchResult, Settings, Status, Token } from './api'
import { HttpClient } from './http'
import type { RequestOptions } from './http'

/** The admin API. The password lives only here, in memory, and goes with every request. */
export function archivistApi(onSessionEnd: () => void): Api {
  let password = ''
  let session = new AbortController()
  const http = new HttpClient({
    // Works at `/`, at `/admin` and below a proxy path: all resolve it to the service root.
    base: 'admin/api/',
    headers: (): Record<string, string> => password ? { 'X-Admin-Password': password } : {},
    onSessionEnd() {
      if (!password) return
      end()
      onSessionEnd()
    },
  })

  function end() {
    password = ''
    session.abort()
    session = new AbortController()
  }
  /** Signing out also stops what still runs. */
  const send = <T = void>(path: string, options: RequestOptions = {}) =>
    http.request<T>(path, { ...options, signal: options.signal ? AbortSignal.any([options.signal, session.signal]) : session.signal })
  const collection = (id: string) => `library/collections/${encodeURIComponent(id)}`

  async function signIn(candidate: string) {
    password = candidate
    try {
      await send('settings', { signIn: true })
    } catch (error) {
      password = ''
      throw error
    }
  }

  return {
    signedIn: async () => password !== '',
    needsSetup: async () => (await send<{ needs_setup: boolean }>('state')).needs_setup,
    async setUp(code, candidate) {
      await send('setup', { method: 'POST', body: { code, password: candidate }, signIn: true })
      await signIn(candidate)
    },
    signIn,
    signOut: async () => end(),
    async changePassword(candidate) {
      await send('password', { method: 'POST', body: { password: candidate } })
      password = candidate
    },
    listCollections: async () => (await send<{ collections: Collection[] }>('library/collections')).collections,
    createCollection: (name, shared) => send('library/collections', { method: 'POST', body: { name, shared } }),
    shareCollection: (id, shared) => send(collection(id), { method: 'PATCH', body: { shared } }),
    deleteCollection: (id) => send(collection(id), { method: 'DELETE' }),
    reindex: (id) => send(`${collection(id)}/reindex`, { method: 'POST', slow: true }),
    listDocuments: async (id, signal) => (await send<{ documents: Doc[] }>(`${collection(id)}/documents`, { signal })).documents,
    addFile: (id, file) => send(`${collection(id)}/files?${new URLSearchParams({ name: file.name })}`, { method: 'POST', body: file, slow: true }),
    addText: (id, title, text) => send(`${collection(id)}/texts`, { method: 'POST', body: { title, text }, slow: true }),
    deleteDocument: (id) => send(`library/documents/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    // The first search loads the models.
    search: (fields, signal) => send<SearchResult>('library/search', { method: 'POST', body: fields, signal, slow: true }),
    getSettings: () => send<Settings>('settings'),
    saveSettings: (change) => send<Settings>('settings', { method: 'PUT', body: change }),
    getStatus: () => send<Status>('status'),
    download: (which) => send('download', { method: 'POST', body: { which } }),
    listTokens: async () => (await send<{ tokens: Token[] }>('tokens')).tokens,
    createToken: (name, delegate) => send('tokens', { method: 'POST', body: { name, delegate } }),
    revokeToken: (id) => send(`tokens/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  }
}

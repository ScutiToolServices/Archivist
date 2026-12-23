import { inject } from 'vue'
import type { InjectionKey } from 'vue'

export interface Collection {
  id: string
  name: string
  owner: string | null
  shared: boolean
  /** Empty until something is indexed. */
  embed_model: string | null
  documents: number
  chunks: number
}

export interface Doc {
  id: string
  title: string
  /** The file name; empty for typed text. */
  source: string | null
  chunks: number
}

export interface Hit {
  text: string
  score: number | null
  document_id: string
  title: string
  collection: string
  page: number | null
}
export interface SearchResult { hits: Hit[]; reranked: boolean; warnings: string[] }
export interface SearchFields { query: string; top_k: number; collection_id?: string }

export type Job = 'embed' | 'rerank' | 'ocr'
export type Mode = 'builtin' | 'http' | 'openai' | 'anthropic' | 'off'
export type Settings = Record<`${Job}_mode`, Mode> & Record<`${Job}_url` | `${Job}_model`, string>
  & Record<`${Job}_token_set`, boolean> & { max_file_mb: number; max_chunks: number }
/** A token that is left out stays saved; an empty one is removed. */
export type SettingsChange = Partial<Omit<Settings, `${Job}_token_set`> & Record<`${Job}_token`, string>>

export interface Status { ready: Record<Job, boolean>; downloading: Job | null }

export interface Token {
  id: string
  name: string
  /** Unix seconds. */
  created: number
  delegate: boolean
}

export interface Api {
  signedIn(): Promise<boolean>
  /** No password is set yet: the app opens its first-run page. */
  needsSetup(): Promise<boolean>
  setUp(code: string, password: string): Promise<void>
  signIn(password: string): Promise<void>
  signOut(): Promise<void>
  changePassword(password: string): Promise<void>
  listCollections(): Promise<Collection[]>
  createCollection(name: string, shared: boolean): Promise<Collection>
  shareCollection(id: string, shared: boolean): Promise<void>
  deleteCollection(id: string): Promise<void>
  reindex(id: string): Promise<void>
  listDocuments(collection: string, signal?: AbortSignal): Promise<Doc[]>
  addFile(collection: string, file: File): Promise<void>
  addText(collection: string, title: string, text: string): Promise<void>
  deleteDocument(id: string): Promise<void>
  search(fields: SearchFields, signal?: AbortSignal): Promise<SearchResult>
  getSettings(): Promise<Settings>
  /** Answers with all settings as they are now. */
  saveSettings(change: SettingsChange): Promise<Settings>
  getStatus(): Promise<Status>
  download(job: Job): Promise<void>
  listTokens(): Promise<Token[]>
  /** `token` comes only now; the server keeps no readable copy. */
  createToken(name: string, delegate: boolean): Promise<{ id: string; token: string }>
  revokeToken(id: string): Promise<void>
}

export const apiKey: InjectionKey<Api> = Symbol('api')
export const useApi = () => inject(apiKey)!

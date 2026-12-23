import { shallowRef } from 'vue'
import type { Api, Collection } from '../api/api'
import { refresh } from '../lib/data'
import { errorText } from '../lib/format'

/** Uploading or reindexing, one at a time. It goes on when the user opens another page. */
export interface Work {
  collection: string
  text: string
  done: number
  /** Missing while nobody knows how long it takes. */
  total?: number
}
export interface Outcome { collection: string; tone: 'positive' | 'error'; text: string; failures: string[] }

export const work = shallowRef<Work>()
export const outcome = shallowRef<Outcome>()
/** Goes up when documents changed, so an open list loads again. */
export const documentsVersion = shallowRef(0)
let run = 0

export function documentsChanged(api: Api) {
  documentsVersion.value++
  refresh(api, 'collections').catch(() => {}) // the page shows its own load error
}

export async function upload(api: Api, { id: collection }: Collection, files: File[]) {
  const mine = ++run
  const failures: string[] = []
  outcome.value = undefined
  for (const [done, file] of files.entries()) {
    work.value = { collection, text: `Indexing ${done + 1} of ${files.length}: ${file.name}`, done, total: files.length }
    try {
      await api.addFile(collection, file)
    } catch (error) {
      failures.push(`${file.name}: ${errorText(error)}`)
    }
    if (mine !== run) return
  }
  const added = files.length - failures.length
  finish(api, { collection, tone: failures.length ? 'error' : 'positive', failures, text: `Added ${added} of ${files.length} ${files.length === 1 ? 'file' : 'files'}.` })
}

export async function reindex(api: Api, { id: collection }: Collection) {
  const mine = ++run
  outcome.value = undefined
  work.value = { collection, text: 'Rebuilding the search index', done: 0 }
  let result: Outcome = { collection, tone: 'positive', text: 'The search index is rebuilt.', failures: [] }
  try {
    await api.reindex(collection)
  } catch (error) {
    result = { collection, tone: 'error', text: `The old index stays. ${errorText(error)}`, failures: [] }
  }
  if (mine === run) finish(api, result)
}

function finish(api: Api, result: Outcome) {
  work.value = undefined
  outcome.value = result
  documentsChanged(api)
}

/** After sign-out. */
export function resetWork() {
  run++
  work.value = outcome.value = undefined
}

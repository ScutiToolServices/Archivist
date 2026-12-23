import { afterEach, expect, test, vi } from 'vitest'
import type { Api, Collection } from '../api/api'
import { outcome, reindex, resetWork, upload, work } from './work'

const collection = { id: 'c' } as Collection
const files = [new File(['1'], 'a.txt'), new File(['2'], 'b.exe'), new File(['3'], 'c.txt')]
const apiWith = (parts: Partial<Api>) => ({ listCollections: async () => [], ...parts }) as unknown as Api
afterEach(resetWork)

test('a file that fails does not stop the others and is named at the end', async () => {
  const addFile = vi.fn(async (_id: string, file: File) => { if (file.name === 'b.exe') throw new Error('Not this type.') })
  const running = upload(apiWith({ addFile }), collection, files)
  expect(work.value).toMatchObject({ collection: 'c', done: 0, total: 3 })
  await running
  expect(addFile).toHaveBeenCalledTimes(3)
  expect(work.value).toBeUndefined()
  expect(outcome.value).toEqual({ collection: 'c', tone: 'error', text: 'Added 2 of 3 files.', failures: ['b.exe: Not this type.'] })
})

test('signing out stops the upload and shows nothing later', async () => {
  const addFile = vi.fn(async () => resetWork())
  await upload(apiWith({ addFile }), collection, files)
  expect(addFile).toHaveBeenCalledTimes(1)
  expect(work.value).toBeUndefined()
  expect(outcome.value).toBeUndefined()
})

test('a failed reindex says so', async () => {
  await reindex(apiWith({ reindex: async () => { throw new Error('The model is missing.') } }), collection)
  expect(outcome.value).toMatchObject({ tone: 'error', text: 'The old index stays. The model is missing.' })
})

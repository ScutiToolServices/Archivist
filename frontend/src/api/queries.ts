import type { Api } from './api'

/** What `useData` can load. Pages that name the same data share it. */
export const QUERIES = {
  collections: (api: Api) => api.listCollections(),
  settings: (api: Api) => api.getSettings(),
  status: (api: Api) => api.getStatus(),
  tokens: (api: Api) => api.listTokens(),
}

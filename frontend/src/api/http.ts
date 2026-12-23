export class ApiError extends Error {
  /** `status` 0: the server was not reached. */
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = 'ApiError'
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  /** A File goes as it is, anything else as JSON. */
  body?: unknown
  signal?: AbortSignal
  /** For sign-in and first run: there a 401 means a wrong password or code, which the page shows. */
  signIn?: boolean
  /** Indexing takes minutes, so it has no time limit. */
  slow?: boolean
}

export interface HttpOptions {
  /** Relative, so the app works below any proxy path. */
  base: string
  headers: () => Record<string, string>
  /** Called when an answer says that the password is no longer right. */
  onSessionEnd: () => void
}

const TIMEOUT_MS = 30_000

/** Sends a request and turns every failure into an ApiError with a text for the user. */
export class HttpClient {
  constructor(private readonly options: HttpOptions) {}

  async request<T>(path: string, { method = 'GET', body, signal, signIn = false, slow = false }: RequestOptions = {}): Promise<T> {
    const file = body instanceof Blob
    const timeout = slow ? undefined : AbortSignal.timeout(TIMEOUT_MS)
    let response: Response | undefined
    let text: string
    try {
      response = await fetch(this.options.base + path, {
        method,
        headers: { ...this.options.headers(), ...(body !== undefined && { 'Content-Type': file ? 'application/octet-stream' : 'application/json' }) },
        body: file ? body : body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.any([signal, timeout].filter((one) => one !== undefined)),
        cache: 'no-store',
        redirect: 'error', // the password header never follows a redirect
      })
      text = await response.text()
    } catch (error) {
      if (signal?.aborted) throw error
      throw new ApiError(timeout?.aborted ? 'The server took too long to answer.' : 'The server could not be reached.', response?.status ?? 0)
    }
    return this.read(response, text, signIn)
  }

  private read<T>({ ok, status }: Response, text: string, signIn: boolean): T {
    let data: unknown
    let readable = true
    try {
      data = text ? JSON.parse(text) : undefined
    } catch {
      readable = false
    }
    if (ok && readable) return data as T
    if (status === 401 && !signIn) this.options.onSessionEnd()
    if (!readable) throw new ApiError(`The server sent an answer that could not be read (HTTP ${status}).`, status)
    const said = (data as { error?: unknown } | null | undefined)?.error
    throw new ApiError(typeof said === 'string' ? said : `The request failed (HTTP ${status}).`, status)
  }
}

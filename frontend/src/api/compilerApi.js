const BACKEND_URL = (import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000').replace(/\/+$/, '')

export class BackendError extends Error {
  constructor(message, status = 0) {
    super(message)
    this.name = 'BackendError'
    this.status = status // 0 means the backend could not be reached
  }
}

async function request(path, { body, signal } = {}) {
  let response
  try {
    response = await fetch(`${BACKEND_URL}${path}`, body === undefined ? { signal } : {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new BackendError(`The PEGASUS backend is unavailable at ${BACKEND_URL}. Start it and try again.`)
  }
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    throw new BackendError(typeof data?.detail === 'string' ? data.detail : 'The backend returned an unexpected response.', response.status)
  }
  return data
}

export async function checkHealth(signal) {
  const data = await request('/api/health', { signal })
  return data.service === 'pegasus-compiler'
}

export function compileSource(source, filename, language) {
  return request('/api/compile', { body: { source, filename, language } })
}

export function runSource(source, filename, stdin = '', { language, trace = false } = {}) {
  return request('/api/run', { body: { source, filename, stdin, language, trace } })
}

/** payload.type is 'chat', 'explain-error' or 'explain-assembly'; the rest is the request body. */
export function askAssistant({ type = 'chat', ...body }) {
  return request(`/api/ai/${type}`, { body })
}

export function getInlineSuggestion(payload, signal) {
  return request('/api/ai/suggest', { body: payload, signal })
}

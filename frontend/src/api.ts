// Public API location; database credentials never belong in frontend code.
const API_BASE_URL = 'http://127.0.0.1:8000'

export class HttpError extends Error {
  readonly status: number
  constructor(status: number) {
    super(`HTTP error: ${status}`)
    this.status = status
  }
}

export async function fetchJson(path: string, signal: AbortSignal): Promise<unknown> {
  const response = await fetch(`${API_BASE_URL}${path}`, { signal })
  if (!response.ok) throw new HttpError(response.status)
  return response.json()
}

export type DocumentRecord = {
  id: number
  title: string
  source_url: string | null
  created_at: string
}

function isHttpUrl(value: string): boolean {
  try {
    const url = new URL(value)
    return /^https?:\/\//i.test(value) && ['http:', 'https:'].includes(url.protocol)
  } catch {
    return false
  }
}

function isDocument(value: unknown): value is DocumentRecord {
  if (typeof value !== 'object' || value === null) return false
  return (
    'id' in value && typeof value.id === 'number' && Number.isSafeInteger(value.id) && value.id > 0 &&
    'title' in value && typeof value.title === 'string' && value.title.trim().length > 0 &&
    'source_url' in value && (value.source_url === null ||
      (typeof value.source_url === 'string' && isHttpUrl(value.source_url))) &&
    'created_at' in value && typeof value.created_at === 'string' &&
    /^\d{4}-\d{2}-\d{2}T.+(?:Z|[+-]\d{2}:\d{2})$/.test(value.created_at) &&
    Number.isFinite(Date.parse(value.created_at))
  )
}

export function parseDocuments(value: unknown): DocumentRecord[] {
  if (!Array.isArray(value) || !value.every(isDocument) ||
      new Set(value.map((document) => document.id)).size !== value.length) {
    throw new Error('Invalid documents response')
  }
  return value
}

export type DocumentDetailRecord = DocumentRecord & { content: string | null }

export function parseDocumentDetail(value: unknown, expectedId: number): DocumentDetailRecord {
  if (!isDocument(value) || value.id !== expectedId || !('content' in value) ||
      (value.content !== null && typeof value.content !== 'string')) {
    throw new Error('Invalid document detail response')
  }
  return value as DocumentDetailRecord
}

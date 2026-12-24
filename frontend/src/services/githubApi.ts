import type {
  FileContentResponse,
  HealthResponse,
  RepositoryInfo,
  RepositoryTreeResponse,
} from '../types/github'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export interface ApiErrorOptions {
  code?: string
  retryAfterSeconds?: number
}

export class ApiError extends Error {
  status: number
  code?: string
  retryAfterSeconds?: number

  constructor(message: string, status: number, options?: ApiErrorOptions) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = options?.code
    this.retryAfterSeconds = options?.retryAfterSeconds
  }
}

async function fetchJson<T>(path: string): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      headers: { Accept: 'application/json' },
    })
  } catch {
    throw new ApiError(
      'Cannot reach the PR Sentinel backend. Make sure FastAPI is running on port 8000.',
      0,
    )
  }

  if (!response.ok) {
    let detail = `Request failed (HTTP ${response.status})`
    try {
      const body = (await response.json()) as { detail?: string }
      if (body?.detail) {
        detail = body.detail
      }
    } catch {
      // Keep default message when response body is not JSON
    }
    throw new ApiError(detail, response.status)
  }

  return (await response.json()) as T
}

export function fetchHealth(): Promise<HealthResponse> {
  return fetchJson<HealthResponse>('/api/health')
}

export function fetchRepository(url: string): Promise<RepositoryInfo> {
  const params = new URLSearchParams({ url })
  return fetchJson<RepositoryInfo>(`/api/github/repository?${params.toString()}`)
}

export function fetchRepositoryTree(
  owner: string,
  repo: string,
  branch: string,
): Promise<RepositoryTreeResponse> {
  const params = new URLSearchParams({ owner, repo, branch })
  return fetchJson<RepositoryTreeResponse>(`/api/github/tree?${params.toString()}`)
}

export function fetchRepositoryFile(
  owner: string,
  repo: string,
  branch: string,
  path: string,
): Promise<FileContentResponse> {
  const params = new URLSearchParams({ owner, repo, branch, path })
  return fetchJson<FileContentResponse>(`/api/github/file?${params.toString()}`)
}

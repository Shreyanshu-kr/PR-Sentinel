import { ApiError } from './githubApi'
import type { AuthenticatedUser } from '../types/auth'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

export function isValidAuthenticatedUser(value: unknown): value is AuthenticatedUser {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    return false
  }
  const record = value as Record<string, unknown>
  const validAvatar =
    record.avatar_url === null ||
    record.avatar_url === undefined ||
    typeof record.avatar_url === 'string'

  return (
    isNonEmptyString(record.user_id) &&
    isNonEmptyString(record.username) &&
    isNonEmptyString(record.csrf_token) &&
    validAvatar
  )
}

export function getGitHubLoginUrl(): string {
  return `${API_BASE_URL}/api/auth/login`
}

export async function fetchCurrentUser(signal?: AbortSignal): Promise<AuthenticatedUser | null> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}/api/auth/me`, {
      method: 'GET',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
      },
      signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err
    }
    throw new ApiError('Unable to reach the authentication service.', 0)
  }

  if (response.status === 401) {
    return null
  }

  if (!response.ok) {
    throw new ApiError(`Authentication check failed (HTTP ${response.status}).`, response.status)
  }

  let data: unknown
  try {
    data = await response.json()
  } catch {
    throw new ApiError('Received an invalid response from the authentication service.', 502)
  }

  if (!isValidAuthenticatedUser(data)) {
    throw new ApiError('Received an unexpected user profile format.', 502)
  }

  return {
    user_id: data.user_id,
    username: data.username,
    avatar_url: data.avatar_url ?? null,
    csrf_token: data.csrf_token,
  }
}

export async function logoutCurrentUser(csrfToken: string): Promise<void> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}/api/auth/logout`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        'X-CSRF-Token': csrfToken,
      },
    })
  } catch {
    throw new ApiError('Unable to reach the authentication service to sign out.', 0)
  }

  if (!response.ok && response.status !== 401) {
    throw new ApiError(`Sign out failed (HTTP ${response.status}).`, response.status)
  }
}

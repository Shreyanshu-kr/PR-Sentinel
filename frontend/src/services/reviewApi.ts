import { ApiError } from './githubApi'
import type { ReviewRequest, ReviewResponse } from '../types/review'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

function isValidReviewResponse(value: unknown): value is ReviewResponse {
  if (!value || typeof value !== 'object') return false
  const obj = value as Record<string, unknown>
  return (
    typeof obj.summary === 'string' &&
    (obj.overall_status === 'passed' || obj.overall_status === 'needs_attention') &&
    Array.isArray(obj.findings)
  )
}

function getFriendlyHttpMessage(status: number, detail?: string): string {
  if (detail) return detail
  switch (status) {
    case 400:
      return 'The submitted file could not be validated for review.'
    case 413:
      return 'This file exceeds the maximum size allowed for AI review.'
    case 422:
      return 'The review request was missing required fields.'
    case 429:
      return 'AI review rate limit or quota was exceeded. Please try again later.'
    case 502:
      return 'The AI review provider returned an invalid or failed response.'
    case 503:
      return 'The AI review service is unavailable or missing server configuration.'
    case 504:
      return 'The AI review request timed out. Please try again.'
    default:
      return `Review request failed (HTTP ${status}).`
  }
}

export async function reviewSourceFile(
  request: ReviewRequest,
  signal?: AbortSignal,
): Promise<ReviewResponse> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}/api/review/file`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(request),
      signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err
    }
    throw new ApiError(
      'Cannot reach the PR Sentinel backend. Make sure FastAPI is running.',
      0,
    )
  }

  if (!response.ok) {
    let detail: string | undefined
    try {
      const body = (await response.json()) as { detail?: unknown }
      if (typeof body?.detail === 'string' && body.detail.trim()) {
        detail = body.detail
      }
    } catch {
      // Ignore non-JSON error bodies and use friendly fallback
    }
    throw new ApiError(getFriendlyHttpMessage(response.status, detail), response.status)
  }

  let data: unknown
  try {
    data = await response.json()
  } catch {
    throw new ApiError('Received an invalid JSON response from the review API.', 502)
  }

  if (!isValidReviewResponse(data)) {
    throw new ApiError(
      'Received an unexpected response format from the review API.',
      502,
    )
  }

  return data
}

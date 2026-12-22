import { ApiError } from './githubApi'
import type { ReviewRequest, ReviewResponse } from '../types/review'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

const VALID_SEVERITIES = new Set(['critical', 'high', 'medium', 'low'])
const VALID_CONFIDENCES = new Set(['high', 'medium', 'low'])
const VALID_CATEGORIES = new Set(['bug', 'security', 'performance', 'code_quality'])
const VALID_SOURCES = new Set(['gemini', 'bandit', 'semgrep'])
const VALID_OVERALL_STATUSES = new Set(['passed', 'needs_attention'])
const VALID_TOOL_NAMES = new Set(['bandit', 'semgrep'])
const VALID_SCANNER_STATUSES = new Set([
  'completed',
  'skipped',
  'unavailable',
  'failed',
  'timed_out',
])
const VALID_STATIC_STATUSES = new Set([
  'completed',
  'partial',
  'skipped',
  'unavailable',
  'failed',
])

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0
}

function isValidFinding(value: unknown): boolean {
  if (!isRecord(value)) return false

  const lineNumber = value.line_number
  const validLineNumber =
    lineNumber === null ||
    lineNumber === undefined ||
    (typeof lineNumber === 'number' && Number.isInteger(lineNumber) && lineNumber >= 1)

  return (
    isNonEmptyString(value.title) &&
    isNonEmptyString(value.description) &&
    typeof value.severity === 'string' &&
    VALID_SEVERITIES.has(value.severity) &&
    typeof value.confidence === 'string' &&
    VALID_CONFIDENCES.has(value.confidence) &&
    typeof value.category === 'string' &&
    VALID_CATEGORIES.has(value.category) &&
    isNonEmptyString(value.file_path) &&
    validLineNumber &&
    isNonEmptyString(value.evidence) &&
    isNonEmptyString(value.suggestion) &&
    typeof value.source === 'string' &&
    VALID_SOURCES.has(value.source)
  )
}

function isValidScannerToolResult(value: unknown): boolean {
  if (!isRecord(value)) return false
  const validMessage =
    value.message === null ||
    value.message === undefined ||
    typeof value.message === 'string'

  return (
    typeof value.name === 'string' &&
    VALID_TOOL_NAMES.has(value.name) &&
    typeof value.status === 'string' &&
    VALID_SCANNER_STATUSES.has(value.status) &&
    typeof value.findings_count === 'number' &&
    Number.isInteger(value.findings_count) &&
    value.findings_count >= 0 &&
    validMessage
  )
}

function isValidStaticAnalysis(value: unknown): boolean {
  if (value === null || value === undefined) return true
  if (!isRecord(value)) return false
  return (
    typeof value.status === 'string' &&
    VALID_STATIC_STATUSES.has(value.status) &&
    Array.isArray(value.tools) &&
    value.tools.every(isValidScannerToolResult)
  )
}

export function isValidReviewResponse(value: unknown): value is ReviewResponse {
  if (!isRecord(value)) return false
  return (
    isNonEmptyString(value.summary) &&
    typeof value.overall_status === 'string' &&
    VALID_OVERALL_STATUSES.has(value.overall_status) &&
    Array.isArray(value.findings) &&
    value.findings.every(isValidFinding) &&
    isValidStaticAnalysis(value.static_analysis)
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

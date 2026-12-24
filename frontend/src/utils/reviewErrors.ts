import { ApiError } from '../services/githubApi'

export interface ReviewErrorState {
  id: number
  status?: number
  code?: string
  message: string
  retryAfterSeconds?: number
}

export interface ReviewFeedback {
  title: string
  message: string
  tone: 'error' | 'warning'
  canRetry: boolean
  code?: string
  retryAfterSeconds?: number
}

export function formatCountdown(totalSeconds: number): string {
  if (!Number.isFinite(totalSeconds) || totalSeconds <= 0) {
    return '00:00'
  }
  const safe = Math.floor(totalSeconds)
  const hours = Math.floor(safe / 3600)
  const minutes = Math.floor((safe % 3600) / 60)
  const seconds = safe % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  if (hours > 0) {
    return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`
  }
  return `${pad(minutes)}:${pad(seconds)}`
}

export function toReviewErrorState(err: unknown, id: number): ReviewErrorState {
  if (err instanceof ApiError) {
    const validRetry =
      typeof err.retryAfterSeconds === 'number' &&
      Number.isSafeInteger(err.retryAfterSeconds) &&
      err.retryAfterSeconds > 0
        ? err.retryAfterSeconds
        : undefined
    return {
      id,
      status: err.status,
      code: err.code,
      message: err.message,
      retryAfterSeconds: validRetry,
    }
  }
  return {
    id,
    message:
      err instanceof Error && err.message.trim()
        ? err.message
        : 'Unable to complete the review request. Please try again.',
  }
}

export function classifyReviewError(error: ReviewErrorState): ReviewFeedback {
  const { status, code, message, retryAfterSeconds } = error

  if (status === 401 && code === 'missing_csrf_token') {
    return {
      title: 'Sign in required',
      message: 'Please sign in with GitHub before running a review.',
      tone: 'warning',
      canRetry: false,
      code,
    }
  }

  if (status === 401) {
    return {
      title: 'Session expired',
      message: 'Your session has expired. Please sign in with GitHub to run reviews.',
      tone: 'warning',
      canRetry: false,
      code,
    }
  }

  if (status === 403) {
    return {
      title: 'Security verification failed',
      message: 'We could not verify this request. Please refresh the page and try again.',
      tone: 'error',
      canRetry: false,
      code,
    }
  }

  if (status === 429) {
    switch (code) {
      case 'rate_limit_exceeded':
        return {
          title: 'Too many requests',
          message: 'Too many requests. Wait before trying again.',
          tone: 'warning',
          canRetry: true,
          code,
          retryAfterSeconds,
        }
      case 'daily_quota_exceeded':
        return {
          title: 'Daily review allowance reached',
          message:
            'Your daily review allowance has been reached. It resets at UTC midnight.',
          tone: 'warning',
          canRetry: true,
          code,
          retryAfterSeconds,
        }
      case 'concurrency_limit_exceeded':
        return {
          title: 'Concurrent review limit reached',
          message:
            'Too many reviews are running simultaneously. Wait for an active review to finish.',
          tone: 'warning',
          canRetry: true,
          code,
          retryAfterSeconds,
        }
      case 'gemini_daily_budget_exceeded':
        return {
          title: 'Service AI capacity reached',
          message:
            "The service's AI review capacity for today has been reached. It resets at UTC midnight.",
          tone: 'warning',
          canRetry: true,
          code,
          retryAfterSeconds,
        }
      default:
        return {
          title: 'Request limit reached',
          message: message || 'Review limit reached. Please wait before trying again.',
          tone: 'warning',
          canRetry: true,
          code,
          retryAfterSeconds,
        }
    }
  }

  if (status === 503) {
    return {
      title: 'Service temporarily unavailable',
      message:
        'The review service is temporarily unavailable. Please try again later.',
      tone: 'warning',
      canRetry: true,
      code,
      retryAfterSeconds,
    }
  }

  return {
    title: 'Review request failed',
    message: message || 'Unable to complete the review request. Please try again.',
    tone: 'error',
    canRetry: true,
    code,
    retryAfterSeconds,
  }
}

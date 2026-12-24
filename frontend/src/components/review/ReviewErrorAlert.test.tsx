import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ReviewErrorAlert from './ReviewErrorAlert'
import {
  classifyReviewError,
  formatCountdown,
  type ReviewErrorState,
} from '../../utils/reviewErrors'

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('reviewErrors classification and formatting', () => {
  it('formats countdowns accurately and handles invalid values safely', () => {
    expect(formatCountdown(45)).toBe('00:45')
    expect(formatCountdown(65)).toBe('01:05')
    expect(formatCountdown(3661)).toBe('01:01:01')
    expect(formatCountdown(0)).toBe('00:00')
    expect(formatCountdown(-10)).toBe('00:00')
    expect(formatCountdown(Number.NaN)).toBe('00:00')
  })

  it.each([
    ['rate_limit_exceeded', 'Too many requests', /wait before trying again/i],
    ['daily_quota_exceeded', 'Daily review allowance reached', /daily review allowance/i],
    ['concurrency_limit_exceeded', 'Concurrent review limit reached', /simultaneously/i],
    [
      'gemini_daily_budget_exceeded',
      'Service AI capacity reached',
      /service's ai review capacity/i,
    ],
  ])('classifies 429 error code %s cleanly', (code, title, pattern) => {
    const result = classifyReviewError({
      id: 1,
      status: 429,
      code,
      message: 'raw message',
      retryAfterSeconds: 30,
    })
    expect(result.title).toBe(title)
    expect(result.message).toMatch(pattern)
    expect(result.canRetry).toBe(true)
    expect(result.retryAfterSeconds).toBe(30)
  })

  it('classifies 401, missing CSRF, 403, 503, and unknown 429 safely', () => {
    expect(
      classifyReviewError({
        id: 1,
        status: 401,
        code: 'missing_csrf_token',
        message: 'missing',
      }),
    ).toMatchObject({ title: 'Sign in required', canRetry: false })

    expect(
      classifyReviewError({ id: 2, status: 401, message: 'expired' }),
    ).toMatchObject({ title: 'Session expired', canRetry: false })

    expect(
      classifyReviewError({ id: 3, status: 403, message: 'secret detail' }),
    ).toMatchObject({
      title: 'Security verification failed',
      canRetry: false,
      message: 'We could not verify this request. Please refresh the page and try again.',
    })

    expect(
      classifyReviewError({ id: 4, status: 503, message: 'Redis down at 10.0.0.1' }),
    ).toMatchObject({
      title: 'Service temporarily unavailable',
      canRetry: true,
      message: 'The review service is temporarily unavailable. Please try again later.',
    })

    expect(
      classifyReviewError({
        id: 5,
        status: 429,
        code: 'unknown_code',
        message: 'Limit reached.',
      }),
    ).toMatchObject({ title: 'Request limit reached', retryAfterSeconds: undefined })
  })
})

describe('ReviewErrorAlert countdown and retry behavior', () => {
  it('ticks down, disables retry while waiting, enables at zero, and never auto-retries', async () => {
    vi.useFakeTimers()
    const onRetry = vi.fn()
    const error: ReviewErrorState = {
      id: 10,
      status: 429,
      code: 'rate_limit_exceeded',
      message: 'Too many requests.',
      retryAfterSeconds: 3,
    }

    render(<ReviewErrorAlert error={error} onRetry={onRetry} headingPrefix="Code review" />)

    expect(screen.getByRole('alert')).toHaveTextContent('Code review: Too many requests')
    expect(screen.getByText('Try again in 00:03')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /wait to retry/i })).toBeDisabled()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(screen.getByText('Try again in 00:02')).toBeInTheDocument()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(screen.getByText('You can try again now.')).toBeInTheDocument()
    const retryBtn = screen.getByRole('button', { name: /try again/i })
    expect(retryBtn).toBeEnabled()
    // Never automatically retried when countdown hit zero
    expect(onRetry).not.toHaveBeenCalled()

    vi.useRealTimers()
    const user = userEvent.setup()
    await user.click(retryBtn)
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('resets countdown independently for separate errors and omits fake countdowns', async () => {
    vi.useFakeTimers()
    const onRetry = vi.fn()

    const { rerender, unmount } = render(
      <ReviewErrorAlert
        error={{
          id: 1,
          status: 429,
          code: 'rate_limit_exceeded',
          message: 'Wait',
          retryAfterSeconds: 45,
        }}
        onRetry={onRetry}
      />,
    )
    expect(screen.getByText('Try again in 00:45')).toBeInTheDocument()

    // New independent error without Retry-After clears previous countdown immediately
    rerender(
      <ReviewErrorAlert
        error={{
          id: 2,
          status: 503,
          message: 'Unavailable',
        }}
        onRetry={onRetry}
      />,
    )
    expect(screen.queryByText(/try again in/i)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /try again/i })).toBeEnabled()

    // Unmount cleans up timers cleanly
    rerender(
      <ReviewErrorAlert
        error={{
          id: 3,
          status: 429,
          code: 'rate_limit_exceeded',
          message: 'Wait',
          retryAfterSeconds: 10,
        }}
        onRetry={onRetry}
      />,
    )
    expect(screen.getByText('Try again in 00:10')).toBeInTheDocument()
    unmount()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('uses elapsed wall-clock time when interval ticks are delayed/suspended', async () => {
    vi.useFakeTimers()
    const baseTime = new Date('2026-12-24T12:00:00Z').getTime()
    vi.setSystemTime(baseTime)
    const onRetry = vi.fn()

    render(
      <ReviewErrorAlert
        error={{
          id: 42,
          status: 429,
          code: 'rate_limit_exceeded',
          message: 'Too many requests.',
          retryAfterSeconds: 10,
        }}
        onRetry={onRetry}
      />,
    )
    expect(screen.getByText('Try again in 00:10')).toBeInTheDocument()

    // Simulate a backgrounded/throttled tab where 6s jumped ahead and tick fires 1s later (7s total elapsed)
    vi.setSystemTime(baseTime + 6000)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(screen.getByText('Try again in 00:03')).toBeInTheDocument()

    // Simulate jumping past expiration
    vi.setSystemTime(baseTime + 12_000)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(screen.getByText('You can try again now.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /try again/i })).toBeEnabled()
    expect(onRetry).not.toHaveBeenCalled()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('handles MAX_SAFE_INTEGER safely and rejects unsafe/invalid retry values', () => {
    vi.useFakeTimers()
    const onRetry = vi.fn()

    const { rerender, unmount } = render(
      <ReviewErrorAlert
        error={{
          id: 100,
          status: 429,
          code: 'rate_limit_exceeded',
          message: 'Wait',
          retryAfterSeconds: Number.MAX_SAFE_INTEGER,
        }}
        onRetry={onRetry}
      />,
    )
    expect(screen.getByText(/try again in \d+:\d{2}:\d{2}/i)).toBeInTheDocument()

    const invalidValues: Array<number | undefined> = [
      Number.MAX_SAFE_INTEGER + 1,
      Number.POSITIVE_INFINITY,
      Number.NaN,
      0,
      -5,
      undefined,
    ]
    invalidValues.forEach((value, idx) => {
      rerender(
        <ReviewErrorAlert
          error={{
            id: 200 + idx,
            status: 429,
            code: 'rate_limit_exceeded',
            message: 'Wait',
            retryAfterSeconds: value,
          }}
          onRetry={onRetry}
        />,
      )
      expect(screen.queryByText(/try again in/i)).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /try again/i })).toBeEnabled()
    })

    unmount()
    expect(vi.getTimerCount()).toBe(0)
  })
})

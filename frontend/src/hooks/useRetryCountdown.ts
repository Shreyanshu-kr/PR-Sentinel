import { useEffect, useState } from 'react'

function normalizeInitialSeconds(value: number | undefined): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value <= 0) {
    return 0
  }
  return value
}

/**
 * Counts down a positive safe-integer Retry-After delay (in seconds) using
 * elapsed wall-clock time so backgrounded/throttled tabs stay accurate.
 * Automatically resets when resetKey changes and cleans up timers on unmount.
 * Never triggers automatic retries.
 */
export function useRetryCountdown(
  retryAfterSeconds: number | undefined,
  resetKey: string | number,
): number {
  const [state, setState] = useState<{ key: string | number; remaining: number }>(() => ({
    key: resetKey,
    remaining: normalizeInitialSeconds(retryAfterSeconds),
  }))

  const activeRemaining =
    state.key === resetKey ? state.remaining : normalizeInitialSeconds(retryAfterSeconds)

  useEffect(() => {
    const initial = normalizeInitialSeconds(retryAfterSeconds)
    setState({ key: resetKey, remaining: initial })
    if (initial <= 0) {
      return
    }

    const expiresAtMs = Date.now() + initial * 1000
    if (!Number.isFinite(expiresAtMs)) {
      return
    }

    const intervalId = window.setInterval(() => {
      const next = Math.max(0, Math.ceil((expiresAtMs - Date.now()) / 1000))
      if (next <= 0) {
        window.clearInterval(intervalId)
      }
      setState({ key: resetKey, remaining: next })
    }, 1000)

    return () => {
      window.clearInterval(intervalId)
    }
  }, [retryAfterSeconds, resetKey])

  return activeRemaining
}

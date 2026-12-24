import { AlertCircle, AlertTriangle, Clock, RefreshCw } from 'lucide-react'
import { useRetryCountdown } from '../../hooks/useRetryCountdown'
import {
  classifyReviewError,
  formatCountdown,
  type ReviewErrorState,
} from '../../utils/reviewErrors'

interface ReviewErrorAlertProps {
  error: ReviewErrorState
  onRetry?: () => void
  headingPrefix?: string
}

export default function ReviewErrorAlert({
  error,
  onRetry,
  headingPrefix,
}: ReviewErrorAlertProps) {
  const feedback = classifyReviewError(error)
  const remaining = useRetryCountdown(feedback.retryAfterSeconds, error.id)
  const hasEnforcedWait =
    typeof feedback.retryAfterSeconds === 'number' &&
    Number.isSafeInteger(feedback.retryAfterSeconds) &&
    feedback.retryAfterSeconds > 0
  const isWaiting = hasEnforcedWait && remaining > 0

  const isWarning = feedback.tone === 'warning'
  const Icon = isWarning ? AlertTriangle : AlertCircle

  return (
    <div
      className={`rounded-xl border p-4 text-sm ${
        isWarning
          ? 'border-amber-500/30 bg-amber-500/10 text-amber-200'
          : 'border-rose-500/30 bg-rose-500/10 text-rose-200'
      }`}
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-3">
          <Icon
            className={`mt-0.5 h-5 w-5 shrink-0 ${
              isWarning ? 'text-amber-400' : 'text-rose-400'
            }`}
            aria-hidden="true"
          />
          <div>
            <div role="alert">
              <p className="font-semibold">
                {headingPrefix ? `${headingPrefix}: ` : ''}
                {feedback.title}
              </p>
              <p
                className={`mt-1 text-xs leading-relaxed ${
                  isWarning ? 'text-amber-200/90' : 'text-rose-200/90'
                }`}
              >
                {feedback.message}
              </p>
            </div>

            {hasEnforcedWait && (
              <p
                aria-live="off"
                className="mt-2 inline-flex items-center gap-1.5 text-xs font-medium text-slate-200"
              >
                <Clock className="h-3.5 w-3.5 text-slate-300" aria-hidden="true" />
                {isWaiting ? (
                  <span className="tabular-nums">
                    Try again in {formatCountdown(remaining)}
                  </span>
                ) : (
                  <span>You can try again now.</span>
                )}
              </p>
            )}
          </div>
        </div>

        {feedback.canRetry && onRetry && (
          <button
            type="button"
            onClick={onRetry}
            disabled={isWaiting}
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            {isWaiting ? 'Wait to retry' : 'Try again'}
          </button>
        )}
      </div>
    </div>
  )
}

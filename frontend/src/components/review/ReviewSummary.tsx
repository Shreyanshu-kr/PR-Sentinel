import { AlertTriangle, CheckCircle2 } from 'lucide-react'
import type { ReviewResponse } from '../../types/review'

interface ReviewSummaryProps {
  review: ReviewResponse
}

export default function ReviewSummary({ review }: ReviewSummaryProps) {
  const counts = review.findings.reduce(
    (acc, finding) => {
      acc[finding.severity] += 1
      return acc
    },
    { critical: 0, high: 0, medium: 0, low: 0 },
  )

  const passed = review.overall_status === 'passed' && review.findings.length === 0

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-base font-semibold text-slate-100">
              Code Review Summary
            </h2>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                passed
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                  : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
              }`}
            >
              {passed ? (
                <>
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Passed
                </>
              ) : (
                <>
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Needs Attention
                </>
              )}
            </span>
          </div>
          <p className="mt-2 max-w-4xl text-sm leading-relaxed text-slate-300">
            {review.summary}
          </p>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2.5 border-t border-slate-800 pt-4 sm:grid-cols-5">
        <div className="rounded-lg bg-slate-950/60 px-3 py-2">
          <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
            Total
          </div>
          <div className="mt-0.5 text-lg font-bold text-slate-100">
            {review.findings.length}
          </div>
        </div>
        <div className="rounded-lg border border-rose-500/20 bg-rose-500/5 px-3 py-2">
          <div className="text-[11px] font-medium uppercase tracking-wide text-rose-400">
            Critical
          </div>
          <div className="mt-0.5 text-lg font-bold text-rose-200">
            {counts.critical}
          </div>
        </div>
        <div className="rounded-lg border border-orange-500/20 bg-orange-500/5 px-3 py-2">
          <div className="text-[11px] font-medium uppercase tracking-wide text-orange-400">
            High
          </div>
          <div className="mt-0.5 text-lg font-bold text-orange-200">
            {counts.high}
          </div>
        </div>
        <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 px-3 py-2">
          <div className="text-[11px] font-medium uppercase tracking-wide text-amber-400">
            Medium
          </div>
          <div className="mt-0.5 text-lg font-bold text-amber-200">
            {counts.medium}
          </div>
        </div>
        <div className="col-span-2 rounded-lg border border-slate-700/60 bg-slate-950/60 px-3 py-2 sm:col-span-1">
          <div className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
            Low
          </div>
          <div className="mt-0.5 text-lg font-bold text-slate-200">
            {counts.low}
          </div>
        </div>
      </div>
    </div>
  )
}

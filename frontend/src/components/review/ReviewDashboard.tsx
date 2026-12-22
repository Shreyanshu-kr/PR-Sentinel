import { useMemo, useState } from 'react'
import { AlertCircle, Loader2 } from 'lucide-react'
import type { ReviewResponse } from '../../types/review'
import FindingsList from './FindingsList'
import ReviewFilters, { type ReviewFilterState } from './ReviewFilters'
import ReviewSummary from './ReviewSummary'
import ScannerStatus from './ScannerStatus'

interface ReviewDashboardProps {
  review: ReviewResponse | null
  loading: boolean
  error: string | null
  filePath: string | null
  onJumpToLine?: (lineNumber: number) => void
}

const DEFAULT_FILTERS: ReviewFilterState = {
  severity: 'all',
  category: 'all',
  source: 'all',
  confidence: 'all',
}

export default function ReviewDashboard({
  review,
  loading,
  error,
  filePath,
  onJumpToLine,
}: ReviewDashboardProps) {
  const [filters, setFilters] = useState<ReviewFilterState>(DEFAULT_FILTERS)

  const filteredFindings = useMemo(() => {
    if (!review) return []
    return review.findings.filter((finding) => {
      if (filters.severity !== 'all' && finding.severity !== filters.severity) {
        return false
      }
      if (filters.category !== 'all' && finding.category !== filters.category) {
        return false
      }
      if (filters.source !== 'all' && finding.source !== filters.source) {
        return false
      }
      if (
        filters.confidence !== 'all' &&
        finding.confidence !== filters.confidence
      ) {
        return false
      }
      return true
    })
  }, [review, filters])

  const hasActiveFilters =
    filters.severity !== 'all' ||
    filters.category !== 'all' ||
    filters.source !== 'all' ||
    filters.confidence !== 'all'

  if (!loading && !error && !review) {
    return null
  }

  return (
    <section
      aria-label="AI Code Review Results"
      className="space-y-4 border-t border-slate-800/80 pt-5"
    >
      {loading ? (
        <div
          role="status"
          className="flex flex-col items-center justify-center rounded-xl border border-slate-800 bg-slate-900/70 px-6 py-10 text-center"
        >
          <Loader2 className="h-6 w-6 animate-spin text-indigo-400" />
          <p className="mt-3 text-sm font-medium text-slate-200">
            Running AI &amp; static analysis review...
          </p>
          {filePath && (
            <p className="mt-1 font-mono text-xs text-slate-500">{filePath}</p>
          )}
        </div>
      ) : error ? (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
          <div>
            <p className="font-semibold">Code review failed</p>
            <p className="mt-1 text-xs text-rose-200/90">{error}</p>
          </div>
        </div>
      ) : review ? (
        <>
          <ReviewSummary review={review} />
          <ScannerStatus staticAnalysis={review.static_analysis} />
          {review.findings.length > 0 && (
            <ReviewFilters
              filters={filters}
              matchedCount={filteredFindings.length}
              totalCount={review.findings.length}
              onChange={setFilters}
              onReset={() => setFilters(DEFAULT_FILTERS)}
            />
          )}
          <FindingsList
            findings={filteredFindings}
            hasActiveFilters={hasActiveFilters}
            totalCount={review.findings.length}
            onJumpToLine={onJumpToLine}
            onResetFilters={() => setFilters(DEFAULT_FILTERS)}
          />
        </>
      ) : null}
    </section>
  )
}

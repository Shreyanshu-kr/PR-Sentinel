import { RotateCcw } from 'lucide-react'
import type {
  ConfidenceLevel,
  FindingCategory,
  FindingSource,
  SeverityLevel,
} from '../../types/review'

export interface ReviewFilterState {
  severity: 'all' | SeverityLevel
  category: 'all' | FindingCategory
  source: 'all' | FindingSource
  confidence: 'all' | ConfidenceLevel
}

interface ReviewFiltersProps {
  filters: ReviewFilterState
  matchedCount: number
  totalCount: number
  onChange: (next: ReviewFilterState) => void
  onReset: () => void
}

export default function ReviewFilters({
  filters,
  matchedCount,
  totalCount,
  onChange,
  onReset,
}: ReviewFiltersProps) {
  const hasActive =
    filters.severity !== 'all' ||
    filters.category !== 'all' ||
    filters.source !== 'all' ||
    filters.confidence !== 'all'

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Filter Findings
        </div>
        <div className="flex items-center gap-3 text-xs">
          <span className="text-slate-400">
            Showing <span className="font-semibold text-slate-100">{matchedCount}</span> of{' '}
            <span className="font-semibold text-slate-100">{totalCount}</span>
          </span>
          {hasActive && (
            <button
              type="button"
              onClick={onReset}
              className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-slate-800 cursor-pointer"
            >
              <RotateCcw className="h-3 w-3" />
              Reset
            </button>
          )}
        </div>
      </div>

      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="flex flex-col gap-1 text-xs text-slate-400">
          Severity
          <select
            aria-label="Filter by severity"
            value={filters.severity}
            onChange={(e) =>
              onChange({
                ...filters,
                severity: e.target.value as ReviewFilterState['severity'],
              })
            }
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">All Severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs text-slate-400">
          Category
          <select
            aria-label="Filter by category"
            value={filters.category}
            onChange={(e) =>
              onChange({
                ...filters,
                category: e.target.value as ReviewFilterState['category'],
              })
            }
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">All Categories</option>
            <option value="bug">Bug</option>
            <option value="security">Security</option>
            <option value="performance">Performance</option>
            <option value="code_quality">Code Quality</option>
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs text-slate-400">
          Source
          <select
            aria-label="Filter by source"
            value={filters.source}
            onChange={(e) =>
              onChange({
                ...filters,
                source: e.target.value as ReviewFilterState['source'],
              })
            }
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">All Sources</option>
            <option value="gemini">Gemini</option>
            <option value="bandit">Bandit</option>
            <option value="semgrep">Semgrep</option>
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs text-slate-400">
          Confidence
          <select
            aria-label="Filter by confidence"
            value={filters.confidence}
            onChange={(e) =>
              onChange({
                ...filters,
                confidence: e.target.value as ReviewFilterState['confidence'],
              })
            }
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">All Confidence</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>
      </div>
    </div>
  )
}

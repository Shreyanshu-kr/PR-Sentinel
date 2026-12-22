import { CheckCircle2, FilterX } from 'lucide-react'
import type { ReviewFinding, SeverityLevel } from '../../types/review'
import FindingCard from './FindingCard'

interface FindingsListProps {
  findings: ReviewFinding[]
  hasActiveFilters: boolean
  totalCount: number
  onJumpToLine?: (lineNumber: number) => void
  onResetFilters?: () => void
}

const SEVERITY_ORDER: Record<SeverityLevel, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
}

export default function FindingsList({
  findings,
  hasActiveFilters,
  totalCount,
  onJumpToLine,
  onResetFilters,
}: FindingsListProps) {
  if (totalCount === 0) {
    return (
      <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 px-6 py-10 text-center">
        <CheckCircle2 className="mx-auto h-8 w-8 text-emerald-400" />
        <p className="mt-3 text-sm font-semibold text-emerald-200">
          No issues identified
        </p>
        <p className="mx-auto mt-1 max-w-md text-xs text-slate-400">
          The enabled AI and static-analysis tools did not report any findings for this file. This does not guarantee the code is completely free of bugs or vulnerabilities.
        </p>
      </div>
    )
  }

  if (findings.length === 0 && hasActiveFilters) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 px-6 py-10 text-center">
        <FilterX className="mx-auto h-7 w-7 text-slate-500" />
        <p className="mt-3 text-sm font-medium text-slate-200">
          No findings match your current filters
        </p>
        {onResetFilters && (
          <button
            type="button"
            onClick={onResetFilters}
            className="mt-3 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 cursor-pointer"
          >
            Reset Filters
          </button>
        )}
      </div>
    )
  }

  const sorted = [...findings].sort(
    (a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity],
  )

  return (
    <div className="space-y-3">
      {sorted.map((finding, index) => (
        <FindingCard
          key={`${finding.source}-${finding.category}-${finding.line_number ?? 'na'}-${finding.title}-${index}`}
          finding={finding}
          onJumpToLine={onJumpToLine}
        />
      ))}
    </div>
  )
}

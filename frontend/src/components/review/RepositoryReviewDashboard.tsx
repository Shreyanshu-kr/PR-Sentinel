import { useMemo, useState } from 'react'
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileCode2,
  FilterX,
  Loader2,
} from 'lucide-react'
import type {
  RepositoryReviewResponse,
  ReviewFinding,
  SeverityLevel,
} from '../../types/review'
import FindingCard from './FindingCard'
import ReviewFilters, { type ReviewFilterState } from './ReviewFilters'
import ScannerStatus from './ScannerStatus'

interface RepositoryReviewDashboardProps {
  review: RepositoryReviewResponse | null
  loading: boolean
  error: string | null
  repoFullName: string
  onOpenFindingLocation?: (filePath: string, lineNumber: number | null) => void
}

const DEFAULT_FILTERS: ReviewFilterState = {
  severity: 'all',
  category: 'all',
  source: 'all',
  confidence: 'all',
}

const SEVERITY_ORDER: Record<SeverityLevel, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
}

export default function RepositoryReviewDashboard({
  review,
  loading,
  error,
  repoFullName,
  onOpenFindingLocation,
}: RepositoryReviewDashboardProps) {
  const [filters, setFilters] = useState<ReviewFilterState>(DEFAULT_FILTERS)
  const [showSkipped, setShowSkipped] = useState(false)

  const filteredGroups = useMemo(() => {
    if (!review) return []
    return review.findings_by_file
      .map((group) => {
        const matched = group.findings
          .filter((finding) => {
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
          .sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])
        return { ...group, findings: matched }
      })
      .filter((group) => group.findings.length > 0)
  }, [review, filters])

  const matchedCount = useMemo(
    () => filteredGroups.reduce((sum, g) => sum + g.findings.length, 0),
    [filteredGroups],
  )

  const hasActiveFilters =
    filters.severity !== 'all' ||
    filters.category !== 'all' ||
    filters.source !== 'all' ||
    filters.confidence !== 'all'

  if (!loading && !error && !review) return null

  const renderStatusBadge = (status: RepositoryReviewResponse['overall_status']) => {
    if (status === 'passed') {
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-semibold text-emerald-300">
          <CheckCircle2 className="h-3.5 w-3.5" />
          Passed
        </span>
      )
    }
    if (status === 'partial') {
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-orange-500/30 bg-orange-500/10 px-2.5 py-0.5 text-xs font-semibold text-orange-300">
          <AlertTriangle className="h-3.5 w-3.5" />
          Partial
        </span>
      )
    }
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 text-xs font-semibold text-amber-300">
        <AlertTriangle className="h-3.5 w-3.5" />
        Needs Attention
      </span>
    )
  }

  return (
    <section
      aria-label="Repository Review Report"
      className="space-y-4 border-t border-slate-800/80 pt-5"
    >
      {loading ? (
        <div
          role="status"
          className="flex flex-col items-center justify-center rounded-xl border border-slate-800 bg-slate-900/70 px-6 py-10 text-center"
        >
          <Loader2 className="h-6 w-6 animate-spin text-indigo-400" />
          <p className="mt-3 text-sm font-medium text-slate-200">
            Running repository-wide AI &amp; static analysis review...
          </p>
          <p className="mt-1 font-mono text-xs text-slate-500">{repoFullName}</p>
        </div>
      ) : error ? (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
          <div>
            <p className="font-semibold">Repository review failed</p>
            <p className="mt-1 text-xs text-rose-200/90">{error}</p>
          </div>
        </div>
      ) : review ? (
        <>
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-base font-semibold text-slate-100">
                Repository Review Report
              </h2>
              {renderStatusBadge(review.overall_status)}
              <span className="rounded-full border border-slate-700 bg-slate-950 px-2.5 py-0.5 font-mono text-[11px] text-slate-300">
                {review.branch}
              </span>
            </div>
            <p className="mt-2 max-w-4xl text-sm leading-relaxed text-slate-300">
              {review.summary}
            </p>

            <div className="mt-4 grid grid-cols-2 gap-2.5 border-t border-slate-800 pt-4 sm:grid-cols-4">
              <div className="rounded-lg bg-slate-950/60 px-3 py-2">
                <div className="text-[11px] uppercase tracking-wide text-slate-500">
                  Discovered
                </div>
                <div className="mt-0.5 text-lg font-bold text-slate-100">
                  {review.total_discovered_files}
                </div>
              </div>
              <div className="rounded-lg bg-slate-950/60 px-3 py-2">
                <div className="text-[11px] uppercase tracking-wide text-emerald-400">
                  Analyzed
                </div>
                <div className="mt-0.5 text-lg font-bold text-emerald-200">
                  {review.total_analyzed_files}
                </div>
              </div>
              <div className="rounded-lg bg-slate-950/60 px-3 py-2">
                <div className="text-[11px] uppercase tracking-wide text-slate-400">
                  Skipped
                </div>
                <div className="mt-0.5 text-lg font-bold text-slate-200">
                  {review.skipped_files.length}
                </div>
              </div>
              <div className="rounded-lg bg-slate-950/60 px-3 py-2">
                <div className="text-[11px] uppercase tracking-wide text-amber-400">
                  Total Findings
                </div>
                <div className="mt-0.5 text-lg font-bold text-amber-200">
                  {review.total_findings}
                </div>
              </div>
            </div>

            <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
              <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  By Severity
                </div>
                <div className="mt-2 grid grid-cols-4 gap-2 text-center text-xs">
                  <div>
                    <div className="text-rose-400">Critical</div>
                    <div className="font-bold text-rose-200">
                      {review.severity_counts.critical}
                    </div>
                  </div>
                  <div>
                    <div className="text-orange-400">High</div>
                    <div className="font-bold text-orange-200">
                      {review.severity_counts.high}
                    </div>
                  </div>
                  <div>
                    <div className="text-amber-400">Medium</div>
                    <div className="font-bold text-amber-200">
                      {review.severity_counts.medium}
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-400">Low</div>
                    <div className="font-bold text-slate-200">
                      {review.severity_counts.low}
                    </div>
                  </div>
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  By Category
                </div>
                <div className="mt-2 grid grid-cols-4 gap-2 text-center text-xs">
                  <div>
                    <div className="text-sky-400">Bug</div>
                    <div className="font-bold text-slate-100">
                      {review.category_counts.bug}
                    </div>
                  </div>
                  <div>
                    <div className="text-rose-400">Security</div>
                    <div className="font-bold text-slate-100">
                      {review.category_counts.security}
                    </div>
                  </div>
                  <div>
                    <div className="text-amber-400">Perf</div>
                    <div className="font-bold text-slate-100">
                      {review.category_counts.performance}
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-400">Quality</div>
                    <div className="font-bold text-slate-100">
                      {review.category_counts.code_quality}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          {review.warnings.length > 0 && (
            <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200">
              <div className="flex items-center gap-2 font-semibold">
                <AlertTriangle className="h-4 w-4 text-amber-400" />
                Warnings &amp; Partial Failures ({review.warnings.length})
              </div>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-amber-200/90">
                {review.warnings.map((warning, idx) => (
                  <li key={idx}>{warning}</li>
                ))}
              </ul>
            </div>
          )}

          <ScannerStatus staticAnalysis={review.static_analysis} />

          {review.skipped_files.length > 0 && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/70">
              <button
                type="button"
                onClick={() => setShowSkipped((prev) => !prev)}
                aria-expanded={showSkipped}
                className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-slate-300 hover:bg-slate-800/40 cursor-pointer"
              >
                <span className="inline-flex items-center gap-1.5">
                  {showSkipped ? (
                    <ChevronDown className="h-4 w-4 text-slate-400" />
                  ) : (
                    <ChevronRight className="h-4 w-4 text-slate-400" />
                  )}
                  Skipped Files ({review.skipped_files.length})
                </span>
              </button>
              {showSkipped && (
                <div className="max-h-56 overflow-y-auto border-t border-slate-800 divide-y divide-slate-800/60">
                  {review.skipped_files.map((item) => (
                    <div
                      key={`${item.path}-${item.reason}`}
                      className="flex flex-col gap-0.5 px-4 py-2 text-xs sm:flex-row sm:items-center sm:justify-between"
                    >
                      <span className="truncate font-mono text-slate-300">
                        {item.path}
                      </span>
                      <span className="shrink-0 text-slate-500">{item.reason}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {review.findings.length > 0 && (
            <ReviewFilters
              filters={filters}
              matchedCount={matchedCount}
              totalCount={review.findings.length}
              onChange={setFilters}
              onReset={() => setFilters(DEFAULT_FILTERS)}
            />
          )}

          {review.total_analyzed_files === 0 && review.findings.length === 0 ? (
            <div className="rounded-xl border border-slate-700/80 bg-slate-900/60 px-6 py-10 text-center">
              <AlertTriangle className="mx-auto h-7 w-7 text-slate-400" />
              <p className="mt-3 text-sm font-semibold text-slate-200">
                No eligible source files were analyzed
              </p>
              <p className="mx-auto mt-1 max-w-md text-xs text-slate-400">
                All discovered files were excluded, unsupported, or failed to load. Expand Skipped Files or Warnings above for details.
              </p>
            </div>
          ) : review.findings.length === 0 ? (
            <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 px-6 py-10 text-center">
              <CheckCircle2 className="mx-auto h-8 w-8 text-emerald-400" />
              <p className="mt-3 text-sm font-semibold text-emerald-200">
                No issues identified across analyzed files
              </p>
              <p className="mx-auto mt-1 max-w-md text-xs text-slate-400">
                This does not guarantee the repository is free of bugs or vulnerabilities.
              </p>
            </div>
          ) : filteredGroups.length === 0 && hasActiveFilters ? (
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 px-6 py-10 text-center">
              <FilterX className="mx-auto h-7 w-7 text-slate-500" />
              <p className="mt-3 text-sm font-medium text-slate-200">
                No findings match your current filters
              </p>
              <button
                type="button"
                onClick={() => setFilters(DEFAULT_FILTERS)}
                className="mt-3 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 cursor-pointer"
              >
                Reset Filters
              </button>
            </div>
          ) : (
            <div className="space-y-4">
              {filteredGroups.map((group) => (
                <div
                  key={group.file_path}
                  className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-900/40 p-4"
                >
                  <div className="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-2">
                    <button
                      type="button"
                      onClick={() => onOpenFindingLocation?.(group.file_path, null)}
                      className="inline-flex min-w-0 items-center gap-2 text-left font-mono text-xs font-semibold text-indigo-300 hover:text-indigo-200 cursor-pointer"
                    >
                      <FileCode2 className="h-4 w-4 shrink-0 text-indigo-400" />
                      <span className="truncate">{group.file_path}</span>
                    </button>
                    <span className="shrink-0 rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-300">
                      {group.findings.length} finding
                      {group.findings.length === 1 ? '' : 's'}
                    </span>
                  </div>
                  <div className="space-y-2.5">
                    {group.findings.map((finding: ReviewFinding, idx: number) => (
                      <FindingCard
                        key={`${finding.source}-${finding.category}-${finding.line_number ?? 'na'}-${finding.title}-${idx}`}
                        finding={finding}
                        onJumpToLine={
                          onOpenFindingLocation
                            ? (line) => onOpenFindingLocation(group.file_path, line)
                            : undefined
                        }
                      />
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      ) : null}
    </section>
  )
}

import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import type { ReviewFinding } from '../../types/review'
import FindingDetail from './FindingDetail'

interface FindingCardProps {
  finding: ReviewFinding
  onJumpToLine?: (lineNumber: number) => void
}

const SEVERITY_STYLES: Record<ReviewFinding['severity'], string> = {
  critical: 'border-rose-500/40 bg-rose-500/15 text-rose-200',
  high: 'border-orange-500/40 bg-orange-500/15 text-orange-200',
  medium: 'border-amber-500/40 bg-amber-500/15 text-amber-200',
  low: 'border-slate-700 bg-slate-800 text-slate-300',
}

const SOURCE_STYLES: Record<ReviewFinding['source'], string> = {
  gemini: 'border-indigo-500/30 bg-indigo-500/10 text-indigo-300',
  bandit: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
  semgrep: 'border-sky-500/30 bg-sky-500/10 text-sky-300',
}

const SOURCE_LABELS: Record<ReviewFinding['source'], string> = {
  gemini: 'Gemini',
  bandit: 'Bandit',
  semgrep: 'Semgrep',
}

const CATEGORY_LABELS: Record<ReviewFinding['category'], string> = {
  bug: 'Bug',
  security: 'Security',
  performance: 'Performance',
  code_quality: 'Code Quality',
}

export default function FindingCard({
  finding,
  onJumpToLine,
}: FindingCardProps) {
  const [expanded, setExpanded] = useState(false)

  return (
    <article className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/70 transition hover:border-slate-700">
      <div className="flex items-start gap-2 px-4 py-3.5">
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          aria-expanded={expanded}
          aria-label={`${expanded ? 'Collapse' : 'Expand'} finding: ${finding.title}`}
          className="mt-0.5 shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
        >
          {expanded ? (
            <ChevronDown className="h-4 w-4" />
          ) : (
            <ChevronRight className="h-4 w-4" />
          )}
        </button>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setExpanded((prev) => !prev)}
              className="text-left text-sm font-semibold text-slate-100 hover:text-white cursor-pointer"
            >
              {finding.title}
            </button>
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
            <span
              className={`rounded-full border px-2 py-0.5 font-semibold capitalize ${SEVERITY_STYLES[finding.severity]}`}
            >
              {finding.severity}
            </span>
            <span className="rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 text-slate-300">
              {CATEGORY_LABELS[finding.category]}
            </span>
            <span
              className={`rounded-full border px-2 py-0.5 font-medium ${SOURCE_STYLES[finding.source]}`}
            >
              {SOURCE_LABELS[finding.source]}
            </span>
            <span className="text-slate-400">
              Confidence:{' '}
              <span className="font-medium capitalize text-slate-200">
                {finding.confidence}
              </span>
            </span>
            <span className="font-mono text-[11px] text-slate-500">
              {finding.file_path}
              {finding.line_number !== null && (
                <>
                  {' · '}
                  {onJumpToLine ? (
                    <button
                      type="button"
                      onClick={() => onJumpToLine(finding.line_number!)}
                      className="text-indigo-400 underline decoration-indigo-500/40 underline-offset-2 hover:text-indigo-300 cursor-pointer"
                    >
                      line {finding.line_number}
                    </button>
                  ) : (
                    <span>line {finding.line_number}</span>
                  )}
                </>
              )}
            </span>
          </div>
        </div>
      </div>

      {expanded && (
        <FindingDetail finding={finding} onJumpToLine={onJumpToLine} />
      )}
    </article>
  )
}

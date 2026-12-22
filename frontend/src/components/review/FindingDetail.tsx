import { Lightbulb } from 'lucide-react'
import type { ReviewFinding } from '../../types/review'

interface FindingDetailProps {
  finding: ReviewFinding
  onJumpToLine?: (lineNumber: number) => void
}

const SOURCE_LABELS: Record<ReviewFinding['source'], string> = {
  gemini: 'Gemini',
  bandit: 'Bandit',
  semgrep: 'Semgrep',
}

export default function FindingDetail({
  finding,
  onJumpToLine,
}: FindingDetailProps) {
  return (
    <div className="space-y-4 border-t border-slate-800 bg-slate-950/40 px-4 py-4 text-sm">
      <div>
        <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Explanation
        </h4>
        <p className="mt-1.5 leading-relaxed text-slate-300">
          {finding.description}
        </p>
      </div>

      <div>
        <div className="flex items-center justify-between gap-2">
          <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Source Evidence
          </h4>
          {finding.line_number !== null && onJumpToLine && (
            <button
              type="button"
              onClick={() => onJumpToLine(finding.line_number!)}
              className="text-xs font-medium text-indigo-400 hover:text-indigo-300 cursor-pointer"
            >
              Highlight line {finding.line_number}
            </button>
          )}
        </div>
        <pre className="mt-1.5 overflow-x-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-200">
          <code>{finding.evidence}</code>
        </pre>
      </div>

      <div className="rounded-lg border border-indigo-500/20 bg-indigo-500/5 p-3">
        <h4 className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-indigo-300">
          <Lightbulb className="h-3.5 w-3.5" />
          Suggested Improvement
        </h4>
        <p className="mt-1.5 text-xs leading-relaxed text-slate-200">
          {finding.suggestion}
        </p>
      </div>

      <dl className="grid grid-cols-2 gap-3 border-t border-slate-800/80 pt-3 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-slate-500">Severity</dt>
          <dd className="mt-0.5 font-medium capitalize text-slate-200">
            {finding.severity}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Confidence</dt>
          <dd className="mt-0.5 font-medium capitalize text-slate-200">
            {finding.confidence}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Source</dt>
          <dd className="mt-0.5 font-medium text-slate-200">
            {SOURCE_LABELS[finding.source]}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Location</dt>
          <dd className="mt-0.5 truncate font-mono text-slate-300" title={finding.file_path}>
            {finding.file_path}
            {finding.line_number !== null ? `:${finding.line_number}` : ''}
          </dd>
        </div>
      </dl>
    </div>
  )
}

import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  MinusCircle,
  XCircle,
} from 'lucide-react'
import type {
  ScannerStatus as ScannerStatusType,
  StaticAnalysisSummary,
} from '../../types/review'

interface ScannerStatusProps {
  staticAnalysis: StaticAnalysisSummary | null
}

const TOOL_LABELS: Record<'bandit' | 'semgrep', string> = {
  bandit: 'Bandit',
  semgrep: 'Semgrep',
}

const STATUS_META: Record<
  ScannerStatusType,
  { label: string; style: string; icon: typeof CheckCircle2 }
> = {
  completed: {
    label: 'Completed',
    style: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
    icon: CheckCircle2,
  },
  skipped: {
    label: 'Skipped',
    style: 'border-slate-700 bg-slate-800/80 text-slate-300',
    icon: MinusCircle,
  },
  unavailable: {
    label: 'Unavailable',
    style: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
    icon: AlertTriangle,
  },
  failed: {
    label: 'Failed',
    style: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
    icon: XCircle,
  },
  timed_out: {
    label: 'Timed Out',
    style: 'border-orange-500/30 bg-orange-500/10 text-orange-300',
    icon: Clock,
  },
}

export default function ScannerStatus({ staticAnalysis }: ScannerStatusProps) {
  if (!staticAnalysis) return null

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Static Analysis Status
        </h3>
        <span className="rounded-full border border-slate-700 bg-slate-950 px-2.5 py-0.5 text-[11px] font-medium capitalize text-slate-300">
          Overall: {staticAnalysis.status}
        </span>
      </div>

      {staticAnalysis.tools.length === 0 ? (
        <p className="mt-2.5 text-xs text-slate-400">
          Static analysis scanners were skipped for this review.
        </p>
      ) : (
        <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          {staticAnalysis.tools.map((tool) => {
            const meta = STATUS_META[tool.status]
            const Icon = meta.icon
            return (
              <div
                key={tool.name}
                className="rounded-lg border border-slate-800 bg-slate-950/60 p-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-slate-100">
                    {TOOL_LABELS[tool.name]}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${meta.style}`}
                  >
                    <Icon className="h-3 w-3" />
                    {meta.label}
                  </span>
                </div>
                <div className="mt-1.5 text-xs text-slate-400">
                  Findings:{' '}
                  <span className="font-semibold text-slate-200">
                    {tool.findings_count}
                  </span>
                </div>
                {tool.message && (
                  <p className="mt-1 text-xs text-slate-500">{tool.message}</p>
                )}
              </div>
            )
          })}
        </div>
      )}

      <p className="mt-3 text-[11px] text-slate-500">
        Scanner availability is tracked separately from the Gemini AI review result.
      </p>
    </section>
  )
}

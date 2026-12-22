import {
  Clock,
  Code2,
  ExternalLink,
  GitBranch,
  GitFork,
  Globe,
  Loader2,
  ShieldAlert,
  Star,
} from 'lucide-react'
import type { RepositoryInfo } from '../../types/github'

interface RepositoryOverviewProps {
  repository: RepositoryInfo
  onReviewRepository?: () => void
  repoReviewLoading?: boolean
}

function formatNumber(value: number): string {
  return new Intl.NumberFormat('en-US').format(value)
}

function formatUpdatedDate(iso: string | null): string {
  if (!iso) return 'Unknown'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(date)
}

export default function RepositoryOverview({
  repository,
  onReviewRepository,
  repoReviewLoading = false,
}: RepositoryOverviewProps) {
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 sm:p-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="truncate text-xl font-bold tracking-tight text-white">
              <span className="font-normal text-slate-400">
                {repository.owner} /{' '}
              </span>
              {repository.name}
            </h2>
            {repository.visibility && (
              <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 text-xs font-medium capitalize text-slate-300">
                <Globe className="h-3 w-3 text-slate-400" />
                {repository.visibility}
              </span>
            )}
          </div>
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-slate-400">
            {repository.description || 'No description provided for this repository.'}
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {onReviewRepository && (
            <button
              type="button"
              onClick={onReviewRepository}
              disabled={repoReviewLoading}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
            >
              {repoReviewLoading ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Reviewing Repo...
                </>
              ) : (
                <>
                  <ShieldAlert className="h-3.5 w-3.5" />
                  Review Entire Repository
                </>
              )}
            </button>
          )}
          <a
            href={repository.html_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-600 hover:bg-slate-800 hover:text-white"
          >
            Open on GitHub
            <ExternalLink className="h-3.5 w-3.5" />
          </a>
        </div>
      </div>

      <div className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-800 pt-4 sm:grid-cols-3 lg:grid-cols-5">
        <div className="rounded-lg bg-slate-950/60 px-3.5 py-2.5">
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <Star className="h-3.5 w-3.5 text-amber-400" />
            Stars
          </div>
          <div className="mt-1 text-sm font-semibold text-slate-100">
            {formatNumber(repository.stars)}
          </div>
        </div>

        <div className="rounded-lg bg-slate-950/60 px-3.5 py-2.5">
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <GitFork className="h-3.5 w-3.5 text-sky-400" />
            Forks
          </div>
          <div className="mt-1 text-sm font-semibold text-slate-100">
            {formatNumber(repository.forks)}
          </div>
        </div>

        <div className="rounded-lg bg-slate-950/60 px-3.5 py-2.5">
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <Code2 className="h-3.5 w-3.5 text-indigo-400" />
            Language
          </div>
          <div className="mt-1 truncate text-sm font-semibold text-slate-100">
            {repository.language || 'Unknown'}
          </div>
        </div>

        <div className="rounded-lg bg-slate-950/60 px-3.5 py-2.5">
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <GitBranch className="h-3.5 w-3.5 text-emerald-400" />
            Default Branch
          </div>
          <div className="mt-1 truncate font-mono text-sm font-semibold text-slate-100">
            {repository.default_branch}
          </div>
        </div>

        <div className="col-span-2 rounded-lg bg-slate-950/60 px-3.5 py-2.5 sm:col-span-1">
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <Clock className="h-3.5 w-3.5 text-slate-400" />
            Last Updated
          </div>
          <div className="mt-1 truncate text-sm font-semibold text-slate-100">
            {formatUpdatedDate(repository.updated_at)}
          </div>
        </div>
      </div>
    </section>
  )
}

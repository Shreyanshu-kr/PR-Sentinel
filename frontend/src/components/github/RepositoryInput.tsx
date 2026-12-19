import { useState, type FormEvent } from 'react'
import { AlertCircle, ArrowRight, Link2, Loader2 } from 'lucide-react'

interface RepositoryInputProps {
  loading: boolean
  error: string | null
  onAnalyze: (url: string) => void
}

const EXAMPLE_REPOS = [
  'https://github.com/pallets/flask',
  'https://github.com/fastapi/fastapi',
  'https://github.com/vitejs/vite',
]

function validateClientUrl(raw: string): string | null {
  const trimmed = raw.trim()
  if (!trimmed) {
    return 'Enter a public GitHub repository URL.'
  }
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol !== 'https:') {
      return 'Only HTTPS URLs are supported (e.g. https://github.com/owner/repo).'
    }
    if (
      parsed.hostname.toLowerCase() !== 'github.com' &&
      parsed.hostname.toLowerCase() !== 'www.github.com'
    ) {
      return 'URL must point to github.com.'
    }
    const parts = parsed.pathname.split('/').filter(Boolean)
    if (parts.length !== 2) {
      return 'Use the format https://github.com/<owner>/<repository>.'
    }
    if (parsed.search || parsed.hash) {
      return 'Remove query parameters and fragments from the URL.'
    }
    return null
  } catch {
    return 'Enter a valid URL (e.g. https://github.com/pallets/flask).'
  }
}

export default function RepositoryInput({
  loading,
  error,
  onAnalyze,
}: RepositoryInputProps) {
  const [url, setUrl] = useState('')
  const [validationError, setValidationError] = useState<string | null>(null)

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const issue = validateClientUrl(url)
    setValidationError(issue)
    if (issue) return
    onAnalyze(url.trim())
  }

  const handleSelectExample = (exampleUrl: string) => {
    setUrl(exampleUrl)
    setValidationError(null)
    onAnalyze(exampleUrl)
  }

  const displayError = validationError ?? error

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 sm:p-6">
      <div className="mb-4">
        <h2 className="text-base font-semibold text-slate-100">
          Analyze a Public GitHub Repository
        </h2>
        <p className="mt-1 text-sm text-slate-400">
          Inspect repository metadata, browse its file structure, and read source files safely.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-3 sm:flex-row">
        <div className="relative flex-1">
          <Link2 className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            type="url"
            value={url}
            onChange={(event) => {
              setUrl(event.target.value)
              if (validationError) setValidationError(null)
            }}
            placeholder="https://github.com/owner/repository"
            aria-label="GitHub repository URL"
            disabled={loading}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 py-2.5 pl-10 pr-4 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 disabled:opacity-60"
          />
        </div>

        <button
          type="submit"
          disabled={loading}
          className="inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer shrink-0"
        >
          {loading ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Analyzing...
            </>
          ) : (
            <>
              Analyze Repository
              <ArrowRight className="h-4 w-4" />
            </>
          )}
        </button>
      </form>

      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span>Try:</span>
        {EXAMPLE_REPOS.map((example) => {
          const shortName = example.replace('https://github.com/', '')
          return (
            <button
              key={example}
              type="button"
              disabled={loading}
              onClick={() => handleSelectExample(example)}
              className="rounded-md border border-slate-800 bg-slate-950/60 px-2.5 py-1 font-mono text-xs text-slate-300 transition hover:border-slate-700 hover:text-white disabled:opacity-50 cursor-pointer"
            >
              {shortName}
            </button>
          )
        })}
      </div>

      {displayError && (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>{displayError}</span>
        </div>
      )}
    </section>
  )
}

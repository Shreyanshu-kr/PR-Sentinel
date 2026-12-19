import { useCallback, useEffect, useState } from 'react'

interface HealthResponse {
  status: string
  service: string
  version: string
  environment: string
  timestamp: string
}

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')
const HEALTH_URL = `${API_BASE_URL}/api/health`

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const checkHealth = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const response = await fetch(HEALTH_URL)
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}: ${response.statusText}`)
      }
      const data: HealthResponse = await response.json()
      setHealth(data)
    } catch (err) {
      setHealth(null)
      setError(err instanceof Error ? err.message : 'Unable to reach backend API')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void checkHealth()
  }, [checkHealth])

  const isHealthy = health?.status === 'ok'

  return (
    <main className="min-h-screen flex items-center justify-center p-6">
      <section className="w-full max-w-lg rounded-2xl border border-slate-800 bg-slate-900/80 p-8 shadow-xl">
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-widest text-indigo-400">
            Initial Setup
          </p>
          <h1 className="mt-1 text-3xl font-bold tracking-tight text-white">
            PR Sentinel
          </h1>
          <p className="mt-2 text-sm text-slate-400">
            AI-Powered Code Review &amp; Repository Intelligence Platform
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-5">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-300">
              Backend Health Check
            </span>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                loading
                  ? 'bg-slate-800 text-slate-300'
                  : isHealthy
                    ? 'bg-emerald-500/15 text-emerald-400'
                    : 'bg-rose-500/15 text-rose-400'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  loading
                    ? 'bg-slate-400 animate-pulse'
                    : isHealthy
                      ? 'bg-emerald-400'
                      : 'bg-rose-400'
                }`}
              />
              {loading ? 'Checking' : isHealthy ? 'Connected' : 'Offline'}
            </span>
          </div>

          <p className="mt-2 text-xs text-slate-500 font-mono">
            GET {HEALTH_URL}
          </p>

          {error && (
            <div className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
              {error}. Make sure the FastAPI backend is running on port 8000.
            </div>
          )}

          {health && (
            <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
              <div>
                <dt className="text-xs text-slate-500">Service</dt>
                <dd className="font-medium text-slate-200">{health.service}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Version</dt>
                <dd className="font-medium text-slate-200">{health.version}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Environment</dt>
                <dd className="font-medium text-slate-200">{health.environment}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Status</dt>
                <dd className="font-medium text-emerald-400">{health.status}</dd>
              </div>
              <div className="col-span-2">
                <dt className="text-xs text-slate-500">Server Time (UTC)</dt>
                <dd className="font-mono text-xs text-slate-300">
                  {health.timestamp}
                </dd>
              </div>
            </dl>
          )}
        </div>

        <button
          type="button"
          onClick={() => void checkHealth()}
          disabled={loading}
          className="mt-6 w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
        >
          {loading ? 'Checking...' : 'Re-check Backend'}
        </button>
      </section>
    </main>
  )
}

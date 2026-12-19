import { useCallback, useEffect, useRef, useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import CodeViewer from './components/github/CodeViewer'
import RepositoryExplorer from './components/github/RepositoryExplorer'
import RepositoryInput from './components/github/RepositoryInput'
import RepositoryOverview from './components/github/RepositoryOverview'
import {
  fetchHealth,
  fetchRepository,
  fetchRepositoryFile,
  fetchRepositoryTree,
} from './services/githubApi'
import type {
  FileContentResponse,
  RepositoryInfo,
  RepositoryTreeResponse,
} from './types/github'

const HEALTH_POLL_INTERVAL_MS = 30_000

export default function App() {
  const [backendStatus, setBackendStatus] = useState<'checking' | 'online' | 'offline'>(
    'checking',
  )

  const [repoLoading, setRepoLoading] = useState(false)
  const [repoError, setRepoError] = useState<string | null>(null)
  const [repository, setRepository] = useState<RepositoryInfo | null>(null)

  const [treeLoading, setTreeLoading] = useState(false)
  const [tree, setTree] = useState<RepositoryTreeResponse | null>(null)

  const [selectedPath, setSelectedPath] = useState<string | null>(null)
  const [fileLoading, setFileLoading] = useState(false)
  const [fileError, setFileError] = useState<string | null>(null)
  const [fileContent, setFileContent] = useState<FileContentResponse | null>(null)

  const fileCacheRef = useRef<Map<string, FileContentResponse>>(new Map())
  const activeRepoRequestRef = useRef(0)
  const activeFileRequestRef = useRef(0)

  useEffect(() => {
    let mounted = true
    let inFlight = false

    const checkBackendHealth = async () => {
      if (inFlight || document.visibilityState === 'hidden') return
      inFlight = true
      try {
        const data = await fetchHealth()
        if (mounted) {
          setBackendStatus(data.status === 'ok' ? 'online' : 'offline')
        }
      } catch {
        if (mounted) setBackendStatus('offline')
      } finally {
        inFlight = false
      }
    }

    void checkBackendHealth()
    const intervalId = window.setInterval(() => {
      void checkBackendHealth()
    }, HEALTH_POLL_INTERVAL_MS)

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        void checkBackendHealth()
      }
    }
    document.addEventListener('visibilitychange', handleVisibilityChange)

    return () => {
      mounted = false
      window.clearInterval(intervalId)
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [])

  const handleAnalyzeRepository = useCallback(async (url: string) => {
    const requestId = ++activeRepoRequestRef.current
    activeFileRequestRef.current += 1

    setRepoLoading(true)
    setRepoError(null)
    setTreeLoading(true)
    setRepository(null)
    setTree(null)
    setSelectedPath(null)
    setFileContent(null)
    setFileError(null)
    fileCacheRef.current.clear()

    try {
      const repoInfo = await fetchRepository(url)
      if (activeRepoRequestRef.current !== requestId) return
      setRepository(repoInfo)
      setRepoLoading(false)

      const repoTree = await fetchRepositoryTree(
        repoInfo.owner,
        repoInfo.name,
        repoInfo.default_branch,
      )
      if (activeRepoRequestRef.current !== requestId) return
      setTree(repoTree)
    } catch (err) {
      if (activeRepoRequestRef.current !== requestId) return
      setRepoError(
        err instanceof Error ? err.message : 'Failed to analyze repository.',
      )
      setRepoLoading(false)
    } finally {
      if (activeRepoRequestRef.current === requestId) {
        setTreeLoading(false)
      }
    }
  }, [])

  const handleSelectFile = useCallback(
    async (path: string) => {
      if (!repository) return

      // Invalidate any pending file request BEFORE checking the cache
      const requestId = ++activeFileRequestRef.current
      setSelectedPath(path)
      setFileError(null)

      const cacheKey = `${repository.owner}/${repository.name}@${repository.default_branch}:${path}`
      const cached = fileCacheRef.current.get(cacheKey)
      if (cached) {
        setFileLoading(false)
        setFileContent(cached)
        return
      }

      setFileLoading(true)
      setFileContent(null)

      try {
        const result = await fetchRepositoryFile(
          repository.owner,
          repository.name,
          repository.default_branch,
          path,
        )
        if (activeFileRequestRef.current !== requestId) return
        fileCacheRef.current.set(cacheKey, result)
        setFileContent(result)
      } catch (err) {
        if (activeFileRequestRef.current !== requestId) return
        setFileError(
          err instanceof Error ? err.message : 'Unable to load source file.',
        )
      } finally {
        if (activeFileRequestRef.current === requestId) {
          setFileLoading(false)
        }
      }
    },
    [repository],
  )

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="sticky top-0 z-10 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-indigo-500/30 bg-indigo-500/10 text-indigo-400">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold leading-none tracking-tight text-white">
                PR Sentinel
              </h1>
              <p className="mt-1 text-xs text-slate-400">
                Repository Intelligence Platform · Phase 2
              </p>
            </div>
          </div>

          <div
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
              backendStatus === 'online'
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                : backendStatus === 'offline'
                  ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                  : 'border-slate-700 bg-slate-900 text-slate-400'
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                backendStatus === 'online'
                  ? 'bg-emerald-400'
                  : backendStatus === 'offline'
                    ? 'bg-rose-400'
                    : 'bg-slate-400 animate-pulse'
              }`}
            />
            {backendStatus === 'online'
              ? 'API Online'
              : backendStatus === 'offline'
                ? 'API Offline'
                : 'Connecting'}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6">
        <RepositoryInput
          loading={repoLoading}
          error={repoError}
          onAnalyze={(url) => void handleAnalyzeRepository(url)}
        />

        {repository && (
          <>
            <RepositoryOverview repository={repository} />

            <div className="grid grid-cols-1 gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
              <RepositoryExplorer
                tree={tree}
                loading={treeLoading}
                selectedPath={selectedPath}
                onSelectFile={(path) => void handleSelectFile(path)}
              />

              <CodeViewer
                file={fileContent}
                loading={fileLoading}
                error={fileError}
                selectedPath={selectedPath}
              />
            </div>
          </>
        )}
      </main>
    </div>
  )
}

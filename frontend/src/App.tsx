import { useCallback, useEffect, useRef, useState } from 'react'
import { ShieldCheck, FileCode2, FolderGit2, ShieldAlert } from 'lucide-react'
import AuthControls from './components/auth/AuthControls'
import CodeViewer from './components/github/CodeViewer'
import RepositoryExplorer from './components/github/RepositoryExplorer'
import RepositoryInput from './components/github/RepositoryInput'
import RepositoryOverview from './components/github/RepositoryOverview'
import RepositoryReviewDashboard from './components/review/RepositoryReviewDashboard'
import ReviewDashboard from './components/review/ReviewDashboard'
import { AuthProvider, useAuth } from './context/AuthContext'
import {
  ApiError,
  fetchHealth,
  fetchRepository,
  fetchRepositoryFile,
  fetchRepositoryTree,
} from './services/githubApi'
import { reviewRepository, reviewSourceFile } from './services/reviewApi'
import type {
  FileContentResponse,
  RepositoryInfo,
  RepositoryTreeResponse,
} from './types/github'
import type { RepositoryReviewResponse, ReviewResponse } from './types/review'
import { toReviewErrorState, type ReviewErrorState } from './utils/reviewErrors'

const HEALTH_POLL_INTERVAL_MS = 30_000

export default function App() {
  return (
    <AuthProvider>
      <DashboardContent />
    </AuthProvider>
  )
}

function DashboardContent() {
  const { csrfToken, clearAuthState } = useAuth()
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
  const [highlightedLine, setHighlightedLine] = useState<number | null>(null)

  const [reviewLoading, setReviewLoading] = useState(false)
  const [reviewError, setReviewError] = useState<ReviewErrorState | null>(null)
  const [reviewResult, setReviewResult] = useState<ReviewResponse | null>(null)

  const [repoReviewLoading, setRepoReviewLoading] = useState(false)
  const [repoReviewError, setRepoReviewError] = useState<ReviewErrorState | null>(null)
  const [repoReviewResult, setRepoReviewResult] =
    useState<RepositoryReviewResponse | null>(null)

  const fileCacheRef = useRef<Map<string, FileContentResponse>>(new Map())
  const activeRepoRequestRef = useRef(0)
  const activeFileRequestRef = useRef(0)
  const activeReviewRequestRef = useRef(0)
  const activeRepoReviewRequestRef = useRef(0)
  const reviewAbortRef = useRef<AbortController | null>(null)
  const repoReviewAbortRef = useRef<AbortController | null>(null)

  const clearReviewState = useCallback(() => {
    activeReviewRequestRef.current += 1
    if (reviewAbortRef.current) {
      reviewAbortRef.current.abort()
      reviewAbortRef.current = null
    }
    setReviewLoading(false)
    setReviewError(null)
    setReviewResult(null)
    setHighlightedLine(null)
  }, [])

  const clearRepoReviewState = useCallback(() => {
    activeRepoReviewRequestRef.current += 1
    if (repoReviewAbortRef.current) {
      repoReviewAbortRef.current.abort()
      repoReviewAbortRef.current = null
    }
    setRepoReviewLoading(false)
    setRepoReviewError(null)
    setRepoReviewResult(null)
  }, [])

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
      if (reviewAbortRef.current) {
        reviewAbortRef.current.abort()
      }
      if (repoReviewAbortRef.current) {
        repoReviewAbortRef.current.abort()
      }
    }
  }, [])

  const handleAnalyzeRepository = useCallback(
    async (url: string) => {
      const requestId = ++activeRepoRequestRef.current
      activeFileRequestRef.current += 1
      clearReviewState()
      clearRepoReviewState()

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
    },
    [clearReviewState, clearRepoReviewState],
  )

  const handleSelectFile = useCallback(
    async (path: string, lineToHighlight: number | null = null) => {
      if (!repository) return

      // Invalidate any pending file request and clear old single-file review BEFORE cache lookup
      const requestId = ++activeFileRequestRef.current
      clearReviewState()
      setSelectedPath(path)
      setFileError(null)
      setHighlightedLine(lineToHighlight)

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
    [repository, clearReviewState],
  )

  const handleReviewFile = useCallback(async () => {
    if (!fileContent || fileContent.is_binary || fileContent.content === null) {
      return
    }

    if (!csrfToken) {
      setReviewError({
        id: ++activeReviewRequestRef.current,
        status: 401,
        code: 'missing_csrf_token',
        message: 'Please sign in with GitHub before running a review.',
      })
      return
    }

    const requestId = ++activeReviewRequestRef.current
    if (reviewAbortRef.current) {
      reviewAbortRef.current.abort()
    }
    const controller = new AbortController()
    reviewAbortRef.current = controller

    setReviewLoading(true)
    setReviewError(null)
    setHighlightedLine(null)

    try {
      const result = await reviewSourceFile(
        {
          source_code: fileContent.content,
          file_path: fileContent.path,
          language: fileContent.language !== 'text' ? fileContent.language : undefined,
        },
        csrfToken,
        controller.signal,
      )
      if (activeReviewRequestRef.current !== requestId) return
      setReviewResult(result)
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      if (activeReviewRequestRef.current !== requestId) return
      if (
        err instanceof ApiError &&
        err.status === 401 &&
        err.code !== 'missing_csrf_token'
      ) {
        clearAuthState()
      }
      setReviewError(toReviewErrorState(err, requestId))
    } finally {
      if (activeReviewRequestRef.current === requestId) {
        setReviewLoading(false)
        if (reviewAbortRef.current === controller) {
          reviewAbortRef.current = null
        }
      }
    }
  }, [fileContent, csrfToken, clearAuthState])

  const handleReviewRepository = useCallback(async () => {
    if (!repository) return
    if (!csrfToken) {
      setRepoReviewError({
        id: ++activeRepoReviewRequestRef.current,
        status: 401,
        code: 'missing_csrf_token',
        message: 'Please sign in with GitHub before running a review.',
      })
      return
    }

    const requestId = ++activeRepoReviewRequestRef.current
    if (repoReviewAbortRef.current) {
      repoReviewAbortRef.current.abort()
    }
    const controller = new AbortController()
    repoReviewAbortRef.current = controller

    setRepoReviewLoading(true)
    setRepoReviewError(null)

    try {
      const result = await reviewRepository(
        {
          url: repository.html_url,
          branch: repository.default_branch,
        },
        csrfToken,
        controller.signal,
      )
      if (activeRepoReviewRequestRef.current !== requestId) return
      setRepoReviewResult(result)
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      if (activeRepoReviewRequestRef.current !== requestId) return
      if (
        err instanceof ApiError &&
        err.status === 401 &&
        err.code !== 'missing_csrf_token'
      ) {
        clearAuthState()
      }
      setRepoReviewError(toReviewErrorState(err, requestId))
    } finally {
      if (activeRepoReviewRequestRef.current === requestId) {
        setRepoReviewLoading(false)
        if (repoReviewAbortRef.current === controller) {
          repoReviewAbortRef.current = null
        }
      }
    }
  }, [repository, csrfToken, clearAuthState])

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
        <header className="sticky top-0 z-10 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur">
          <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-indigo-500/30 bg-indigo-500/10 text-indigo-400">
                <ShieldCheck className="h-5 w-5" />
              </div>
              <div>
                <h1 className="text-base font-bold leading-none tracking-tight text-white">
                  PR Sentinel
                </h1>
                <p className="mt-1 text-xs text-slate-400">
                  Repository Intelligence &amp; Code Review · Phase 3.6
                </p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <AuthControls />
              <div
                role="status"
                aria-live="polite"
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
          </div>
        </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6">
        <RepositoryInput
          loading={repoLoading}
          error={repoError}
          onAnalyze={(url) => void handleAnalyzeRepository(url)}
        />

        {!repository && !repoLoading && !repoError && (
          <section
            aria-label="Getting Started"
            className="grid grid-cols-1 gap-4 rounded-xl border border-slate-800/80 bg-slate-900/40 p-6 sm:grid-cols-3"
          >
            <div className="space-y-1.5">
              <div className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-800 bg-slate-950 text-indigo-400">
                <FolderGit2 className="h-4 w-4" />
              </div>
              <h3 className="text-sm font-semibold text-slate-200">
                1. Load a Repository
              </h3>
              <p className="text-xs leading-relaxed text-slate-400">
                Paste any public HTTPS GitHub repository URL to inspect metadata and browse its file hierarchy.
              </p>
            </div>
            <div className="space-y-1.5">
              <div className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-800 bg-slate-950 text-sky-400">
                <FileCode2 className="h-4 w-4" />
              </div>
              <h3 className="text-sm font-semibold text-slate-200">
                2. Inspect or Review Files
              </h3>
              <p className="text-xs leading-relaxed text-slate-400">
                Read source files safely in the viewer and explicitly trigger single-file AI + static analysis.
              </p>
            </div>
            <div className="space-y-1.5">
              <div className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-800 bg-slate-950 text-amber-400">
                <ShieldAlert className="h-4 w-4" />
              </div>
              <h3 className="text-sm font-semibold text-slate-200">
                3. Review the Repository
              </h3>
              <p className="text-xs leading-relaxed text-slate-400">
                Run bounded repository-wide scans combining Bandit, local Semgrep rules, and Gemini AI findings.
              </p>
            </div>
          </section>
        )}

        {repository && (
          <>
            <RepositoryOverview
              repository={repository}
              onReviewRepository={() => void handleReviewRepository()}
              repoReviewLoading={repoReviewLoading}
            />

            <RepositoryReviewDashboard
              key={repository.full_name}
              review={repoReviewResult}
              loading={repoReviewLoading}
              error={repoReviewError}
              repoFullName={repository.full_name}
              onOpenFindingLocation={(filePath, line) =>
                void handleSelectFile(filePath, line)
              }
              onRetry={() => void handleReviewRepository()}
            />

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
                onReviewFile={() => void handleReviewFile()}
                reviewLoading={reviewLoading}
                highlightedLine={highlightedLine}
              />
            </div>

            <ReviewDashboard
              key={selectedPath ?? 'none'}
              review={reviewResult}
              loading={reviewLoading}
              error={reviewError}
              filePath={selectedPath}
              onJumpToLine={(line) => setHighlightedLine(line)}
              onRetry={() => void handleReviewFile()}
            />
          </>
        )}
      </main>
    </div>
  )
}

import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type {
  FileContentResponse,
  HealthResponse,
  RepositoryInfo,
  RepositoryTreeResponse,
} from './types/github'
import type { ReviewResponse } from './types/review'

function createDeferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const mockHealth: HealthResponse = {
  status: 'ok',
  service: 'PR Sentinel API',
  version: '0.4.0',
  environment: 'test',
  timestamp: '2026-12-22T00:00:00Z',
}

const mockRepo: RepositoryInfo = {
  name: 'demo',
  owner: 'acme',
  full_name: 'acme/demo',
  description: 'Demo repository for review tests.',
  stars: 100,
  forks: 20,
  language: 'Python',
  default_branch: 'main',
  html_url: 'https://github.com/acme/demo',
  updated_at: '2026-12-20T00:00:00Z',
  visibility: 'public',
  is_private: false,
}

const mockTree: RepositoryTreeResponse = {
  owner: 'acme',
  repo: 'demo',
  default_branch: 'main',
  truncated: false,
  limit_reached: false,
  total_items: 3,
  ignored_items: 0,
  items: [
    { path: 'app.py', name: 'app.py', type: 'blob', size: 120 },
    { path: 'utils.py', name: 'utils.py', type: 'blob', size: 40 },
    { path: 'logo.png', name: 'logo.png', type: 'blob', size: 2048 },
  ],
}

const appFile: FileContentResponse = {
  owner: 'acme',
  repo: 'demo',
  branch: 'main',
  path: 'app.py',
  name: 'app.py',
  size: 120,
  language: 'python',
  encoding: 'utf-8',
  is_binary: false,
  content: 'import os\nos.system(cmd)\nprint("ok")\n',
  message: null,
}

const utilsFile: FileContentResponse = {
  owner: 'acme',
  repo: 'demo',
  branch: 'main',
  path: 'utils.py',
  name: 'utils.py',
  size: 40,
  language: 'python',
  encoding: 'utf-8',
  is_binary: false,
  content: 'def add(a, b):\n    return a + b\n',
  message: null,
}

const binaryFile: FileContentResponse = {
  owner: 'acme',
  repo: 'demo',
  branch: 'main',
  path: 'logo.png',
  name: 'logo.png',
  size: 2048,
  language: 'text',
  encoding: 'binary',
  is_binary: true,
  content: null,
  message: 'Binary file detected.',
}

const mockReview: ReviewResponse = {
  summary: 'Detected command injection and minor code-quality issues.',
  overall_status: 'needs_attention',
  findings: [
    {
      title: 'Bandit B605: start process with a shell',
      description: 'Shell execution may allow command injection.',
      severity: 'high',
      confidence: 'high',
      category: 'security',
      file_path: 'app.py',
      line_number: 2,
      evidence: 'os.system(cmd)',
      suggestion: 'Use subprocess.run with shell=False.',
      source: 'bandit',
    },
    {
      title: 'Debug print statement',
      description: 'Avoid leaving print calls in production code.',
      severity: 'low',
      confidence: 'medium',
      category: 'code_quality',
      file_path: 'app.py',
      line_number: 3,
      evidence: 'print("ok")',
      suggestion: 'Use structured logging instead.',
      source: 'gemini',
    },
    {
      title: 'Semgrep: potential shell call',
      description: 'Pattern matches os.system call.',
      severity: 'critical',
      confidence: 'low',
      category: 'security',
      file_path: 'app.py',
      line_number: 2,
      evidence: 'os.system(cmd)',
      suggestion: 'Replace with safer API.',
      source: 'semgrep',
    },
  ],
  static_analysis: {
    status: 'partial',
    tools: [
      { name: 'bandit', status: 'completed', findings_count: 1, message: null },
      {
        name: 'semgrep',
        status: 'unavailable',
        findings_count: 0,
        message: 'Semgrep executable not found.',
      },
    ],
  },
}

const cleanReview: ReviewResponse = {
  summary: 'No issues detected in this helper file.',
  overall_status: 'passed',
  findings: [],
  static_analysis: {
    status: 'completed',
    tools: [
      { name: 'bandit', status: 'completed', findings_count: 0, message: null },
      { name: 'semgrep', status: 'completed', findings_count: 0, message: null },
    ],
  },
}

const mockAuthUser = {
  user_id: '101',
  username: 'alice',
  avatar_url: 'https://avatars.githubusercontent.com/u/101',
  csrf_token: 'csrf-alice-token',
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('AI Code Review Dashboard', () => {
  async function openDemoRepo(user: ReturnType<typeof userEvent.setup>) {
    render(<App />)
    await user.type(
      screen.getByLabelText('GitHub repository URL'),
      'https://github.com/acme/demo',
    )
    await user.click(screen.getByRole('button', { name: /analyze repository/i }))
    await screen.findByRole('button', { name: 'app.py' })
  }

  it('never triggers review automatically and hides button for binary files', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) return Promise.resolve(jsonResponse(mockAuthUser))
      if (url.includes('/api/github/repository')) return Promise.resolve(jsonResponse(mockRepo))
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      if (url.includes('path=logo.png')) return Promise.resolve(jsonResponse(binaryFile))
      if (url.includes('path=app.py')) return Promise.resolve(jsonResponse(appFile))
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    await openDemoRepo(user)

    await user.click(screen.getByRole('button', { name: 'logo.png' }))
    expect(await screen.findByText('Preview unavailable')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /review this file/i }),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'app.py' }))
    expect(
      await screen.findByRole('button', { name: /review this file/i }),
    ).toBeEnabled()

    // Ensure no POST /api/review/file was called automatically
    const reviewCalls = fetchMock.mock.calls.filter(([url]) =>
      String(url).includes('/api/review/file'),
    )
    expect(reviewCalls).toHaveLength(0)
  })

  it('sends correct payload, renders findings, expands details, and filters results', async () => {
    let capturedBody: Record<string, unknown> | null = null
    let capturedInit: RequestInit | undefined

    vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) return Promise.resolve(jsonResponse(mockAuthUser))
      if (url.includes('/api/github/repository')) return Promise.resolve(jsonResponse(mockRepo))
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      if (url.includes('path=app.py')) return Promise.resolve(jsonResponse(appFile))
      if (url.includes('/api/review/file')) {
        capturedInit = init
        capturedBody = JSON.parse(String(init?.body ?? '{}'))
        return Promise.resolve(jsonResponse(mockReview))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    await openDemoRepo(user)
    await screen.findByText('alice')
    await user.click(screen.getByRole('button', { name: 'app.py' }))
    await user.click(await screen.findByRole('button', { name: /review this file/i }))

    expect(
      await screen.findByText('Detected command injection and minor code-quality issues.'),
    ).toBeInTheDocument()
    expect(capturedInit?.credentials).toBe('include')
    expect(capturedInit?.headers).toEqual(
      expect.objectContaining({ 'X-CSRF-Token': 'csrf-alice-token' }),
    )
    expect(capturedBody).toEqual({
      source_code: appFile.content,
      file_path: 'app.py',
      language: 'python',
    })

    // Scanner status panel displays partial + unavailable accurately
    expect(screen.getByText('Overall: partial')).toBeInTheDocument()
    expect(screen.getByText('Unavailable')).toBeInTheDocument()
    expect(screen.getByText('Semgrep executable not found.')).toBeInTheDocument()

    // Expand a finding to verify evidence and suggestion
    await user.click(
      screen.getByRole('button', {
        name: /expand finding: bandit b605/i,
      }),
    )
    expect(
      await screen.findByText('Use subprocess.run with shell=False.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Source Evidence')).toBeInTheDocument()

    // Filter by severity, category, source, confidence, then reset
    const resultsRegion = screen.getByLabelText('AI Code Review Results')
    await user.selectOptions(screen.getByLabelText('Filter by severity'), 'low')
    expect(within(resultsRegion).getByText('Debug print statement')).toBeInTheDocument()
    expect(
      within(resultsRegion).queryByText('Bandit B605: start process with a shell'),
    ).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Filter by severity'), 'all')
    await user.selectOptions(screen.getByLabelText('Filter by source'), 'semgrep')
    expect(
      within(resultsRegion).getByText('Semgrep: potential shell call'),
    ).toBeInTheDocument()
    expect(
      within(resultsRegion).queryByText('Debug print statement'),
    ).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Filter by source'), 'all')
    await user.selectOptions(screen.getByLabelText('Filter by category'), 'performance')
    expect(
      within(resultsRegion).getByText('No findings match your current filters'),
    ).toBeInTheDocument()

    await user.click(within(resultsRegion).getAllByRole('button', { name: /reset/i })[0])
    await user.selectOptions(screen.getByLabelText('Filter by confidence'), 'high')
    expect(
      within(resultsRegion).getByText('Bandit B605: start process with a shell'),
    ).toBeInTheDocument()
    expect(
      within(resultsRegion).queryByText('Debug print statement'),
    ).not.toBeInTheDocument()
  })

  it('renders clean review state, handles API errors, and clears stale reviews on file change', async () => {
    const slowReview = createDeferred<Response>()
    let reviewCall = 0

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) return Promise.resolve(jsonResponse(mockAuthUser))
      if (url.includes('/api/github/repository')) return Promise.resolve(jsonResponse(mockRepo))
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      if (url.includes('path=app.py')) return Promise.resolve(jsonResponse(appFile))
      if (url.includes('path=utils.py')) return Promise.resolve(jsonResponse(utilsFile))
      if (url.includes('/api/review/file')) {
        reviewCall += 1
        if (reviewCall === 1) return slowReview.promise
        if (reviewCall === 2) return Promise.resolve(jsonResponse(cleanReview))
        return Promise.resolve(
          jsonResponse({ detail: 'Gemini API rate limit exceeded.' }, 429),
        )
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    await openDemoRepo(user)
    await screen.findByText('alice')

    // Start slow review on app.py
    await user.click(screen.getByRole('button', { name: 'app.py' }))
    await user.click(await screen.findByRole('button', { name: /review this file/i }))
    expect(
      await screen.findByText(/running ai & static analysis review/i),
    ).toBeInTheDocument()

    // Switch to utils.py before app.py review finishes
    await user.click(screen.getByRole('button', { name: 'utils.py' }))
    expect(
      screen.queryByText(/running ai & static analysis review/i),
    ).not.toBeInTheDocument()

    // Let stale app.py review resolve -> must NOT appear for utils.py
    await act(async () => {
      slowReview.resolve(jsonResponse(mockReview))
    })
    await waitFor(() => {
      expect(
        screen.queryByText('Detected command injection and minor code-quality issues.'),
      ).not.toBeInTheDocument()
    })

    // Run clean review on utils.py
    await user.click(await screen.findByRole('button', { name: /review this file/i }))
    expect(await screen.findByText('No issues identified')).toBeInTheDocument()
    expect(screen.getByText('Passed')).toBeInTheDocument()

    // Run review again to test API error state (HTTP 429)
    await user.click(screen.getByRole('button', { name: /review this file/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Gemini API rate limit exceeded.',
    )
  })

  it('clears auth state and shows sign-in prompt when review returns 401', async () => {
    let reviewCalls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) return Promise.resolve(jsonResponse(mockAuthUser))
      if (url.includes('/api/github/repository')) return Promise.resolve(jsonResponse(mockRepo))
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      if (url.includes('path=app.py')) return Promise.resolve(jsonResponse(appFile))
      if (url.includes('/api/review/file')) {
        reviewCalls += 1
        return Promise.resolve(jsonResponse({ detail: 'Authentication required.' }, 401))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    await openDemoRepo(user)
    await screen.findByText('alice')

    await user.click(screen.getByRole('button', { name: 'app.py' }))
    await user.click(await screen.findByRole('button', { name: /review this file/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/session has expired/i)
    expect(
      await screen.findByRole('button', { name: /sign in with github/i }),
    ).toBeInTheDocument()
    expect(screen.queryByText('alice')).not.toBeInTheDocument()
    expect(reviewCalls).toBe(1)
  })
})

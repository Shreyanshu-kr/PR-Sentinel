import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { isValidRepositoryReviewResponse } from './services/reviewApi'
import type {
  HealthResponse,
  RepositoryInfo,
  RepositoryTreeResponse,
} from './types/github'
import type { RepositoryReviewResponse } from './types/review'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const mockHealth: HealthResponse = {
  status: 'ok',
  service: 'PR Sentinel API',
  version: '0.5.0',
  environment: 'test',
  timestamp: '2026-12-22T00:00:00Z',
}

const mockRepo: RepositoryInfo = {
  name: 'demo',
  owner: 'acme',
  full_name: 'acme/demo',
  description: 'Demo repository for full review.',
  stars: 50,
  forks: 10,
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
  total_items: 2,
  ignored_items: 0,
  items: [
    { path: 'app.py', name: 'app.py', type: 'blob', size: 100 },
    { path: 'util.js', name: 'util.js', type: 'blob', size: 80 },
  ],
}

const mockRepoReview: RepositoryReviewResponse = {
  repository: mockRepo,
  branch: 'main',
  overall_status: 'partial',
  summary: 'Analyzed 2 source file(s) in acme/demo (1 skipped) and found 2 potential issue(s).',
  total_discovered_files: 3,
  total_analyzed_files: 2,
  total_findings: 2,
  severity_counts: { critical: 0, high: 1, medium: 1, low: 0 },
  category_counts: { bug: 0, security: 2, performance: 0, code_quality: 0 },
  findings: [
    {
      title: 'Bandit B605: shell',
      description: 'Shell execution.',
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
      title: 'Semgrep: innerHTML XSS',
      description: 'Unsafe innerHTML.',
      severity: 'medium',
      confidence: 'medium',
      category: 'security',
      file_path: 'util.js',
      line_number: 1,
      evidence: 'el.innerHTML = data;',
      suggestion: 'Use textContent.',
      source: 'semgrep',
    },
  ],
  findings_by_file: [
    {
      file_path: 'app.py',
      findings_count: 1,
      findings: [
        {
          title: 'Bandit B605: shell',
          description: 'Shell execution.',
          severity: 'high',
          confidence: 'high',
          category: 'security',
          file_path: 'app.py',
          line_number: 2,
          evidence: 'os.system(cmd)',
          suggestion: 'Use subprocess.run with shell=False.',
          source: 'bandit',
        },
      ],
    },
    {
      file_path: 'util.js',
      findings_count: 1,
      findings: [
        {
          title: 'Semgrep: innerHTML XSS',
          description: 'Unsafe innerHTML.',
          severity: 'medium',
          confidence: 'medium',
          category: 'security',
          file_path: 'util.js',
          line_number: 1,
          evidence: 'el.innerHTML = data;',
          suggestion: 'Use textContent.',
          source: 'semgrep',
        },
      ],
    },
  ],
  skipped_files: [
    { path: '.env', reason: 'Excluded security-sensitive or credential file' },
  ],
  warnings: ['Review failed for src/slow.py: timeout'],
  static_analysis: {
    status: 'completed',
    tools: [
      { name: 'bandit', status: 'completed', findings_count: 1, message: null },
      { name: 'semgrep', status: 'completed', findings_count: 1, message: null },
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

describe('Full Repository Review Dashboard', () => {
  it('validates repository review response shapes strictly', () => {
    expect(isValidRepositoryReviewResponse(mockRepoReview)).toBe(true)
    expect(isValidRepositoryReviewResponse({ ...mockRepoReview, overall_status: 'bad' })).toBe(
      false,
    )
    expect(
      isValidRepositoryReviewResponse({
        ...mockRepoReview,
        severity_counts: { critical: -1, high: 0, medium: 0, low: 0 },
      }),
    ).toBe(false)
    expect(isValidRepositoryReviewResponse({})).toBe(false)
  })

  it('runs explicit repository review, displays grouped findings, warnings, skipped files, and filters', async () => {
    let capturedBody: Record<string, unknown> | null = null
    let capturedInit: RequestInit | undefined
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) return Promise.resolve(jsonResponse(mockAuthUser))
      if (url.includes('/api/github/repository')) return Promise.resolve(jsonResponse(mockRepo))
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      if (url.includes('/api/review/repository')) {
        capturedInit = init
        capturedBody = JSON.parse(String(init?.body ?? '{}'))
        return Promise.resolve(jsonResponse(mockRepoReview))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    render(<App />)
    await screen.findByText('alice')

    await user.type(
      screen.getByLabelText('GitHub repository URL'),
      'https://github.com/acme/demo',
    )
    await user.click(screen.getByRole('button', { name: /analyze repository/i }))

    const repoBtn = await screen.findByRole('button', {
      name: /review entire repository/i,
    })

    // Ensure repository review did NOT run automatically
    expect(
      fetchMock.mock.calls.filter(([url]) =>
        String(url).includes('/api/review/repository'),
      ),
    ).toHaveLength(0)

    await user.click(repoBtn)

    const report = await screen.findByLabelText('Repository Review Report')
    expect(capturedInit?.credentials).toBe('include')
    expect(capturedInit?.headers).toEqual(
      expect.objectContaining({ 'X-CSRF-Token': 'csrf-alice-token' }),
    )
    expect(capturedBody).toEqual({
      url: 'https://github.com/acme/demo',
      branch: 'main',
    })
    expect(within(report).getByText('Partial')).toBeInTheDocument()
    expect(
      within(report).getByText('Review failed for src/slow.py: timeout'),
    ).toBeInTheDocument()
    expect(within(report).getByText('Bandit B605: shell')).toBeInTheDocument()
    expect(within(report).getByText('Semgrep: innerHTML XSS')).toBeInTheDocument()

    // Expand skipped files panel
    await user.click(within(report).getByRole('button', { name: /skipped files/i }))
    expect(within(report).getByText('.env')).toBeInTheDocument()

    // Filter findings by source
    await user.selectOptions(
      within(report).getByLabelText('Filter by source'),
      'semgrep',
    )
    expect(within(report).getByText('Semgrep: innerHTML XSS')).toBeInTheDocument()
    expect(
      within(report).queryByText('Bandit B605: shell'),
    ).not.toBeInTheDocument()
  })

  it('displays API error when repository review fails', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) return Promise.resolve(jsonResponse(mockAuthUser))
      if (url.includes('/api/github/repository')) return Promise.resolve(jsonResponse(mockRepo))
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      if (url.includes('/api/review/repository')) {
        return Promise.resolve(
          jsonResponse({ detail: 'GitHub rate limit exceeded.' }, 429),
        )
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    render(<App />)
    await screen.findByText('alice')

    await user.type(
      screen.getByLabelText('GitHub repository URL'),
      'https://github.com/acme/demo',
    )
    await user.click(screen.getByRole('button', { name: /analyze repository/i }))
    await user.click(
      await screen.findByRole('button', { name: /review entire repository/i }),
    )

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'GitHub rate limit exceeded.',
    )
  })

  it('shows honest empty message when zero eligible files were analyzed', async () => {
    const emptyRepoReview: RepositoryReviewResponse = {
      ...mockRepoReview,
      overall_status: 'passed',
      summary: 'No eligible source files were analyzed in acme/demo (1 skipped).',
      total_discovered_files: 1,
      total_analyzed_files: 0,
      total_findings: 0,
      severity_counts: { critical: 0, high: 0, medium: 0, low: 0 },
      category_counts: { bug: 0, security: 0, performance: 0, code_quality: 0 },
      findings: [],
      findings_by_file: [],
      warnings: [],
    }

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) return Promise.resolve(jsonResponse(mockAuthUser))
      if (url.includes('/api/github/repository')) return Promise.resolve(jsonResponse(mockRepo))
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      if (url.includes('/api/review/repository')) {
        return Promise.resolve(jsonResponse(emptyRepoReview))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    render(<App />)
    await screen.findByText('alice')

    await user.type(
      screen.getByLabelText('GitHub repository URL'),
      'https://github.com/acme/demo',
    )
    await user.click(screen.getByRole('button', { name: /analyze repository/i }))
    await user.click(
      await screen.findByRole('button', { name: /review entire repository/i }),
    )

    expect(
      await screen.findByText('No eligible source files were analyzed'),
    ).toBeInTheDocument()
  })
})

import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type {
  FileContentResponse,
  HealthResponse,
  RepositoryInfo,
  RepositoryTreeResponse,
} from './types/github'

function createDeferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const mockHealth: HealthResponse = {
  status: 'ok',
  service: 'PR Sentinel API',
  version: '0.2.0',
  environment: 'test',
  timestamp: '2026-12-20T00:00:00Z',
}

const mockRepo: RepositoryInfo = {
  name: 'flask',
  owner: 'pallets',
  full_name: 'pallets/flask',
  description: 'The Python micro framework.',
  stars: 73660,
  forks: 17366,
  language: 'Python',
  default_branch: 'main',
  html_url: 'https://github.com/pallets/flask',
  updated_at: '2026-12-19T20:00:00Z',
  visibility: 'public',
  is_private: false,
}

const mockTree: RepositoryTreeResponse = {
  owner: 'pallets',
  repo: 'flask',
  default_branch: 'main',
  truncated: false,
  limit_reached: false,
  total_items: 2,
  ignored_items: 0,
  items: [
    { path: 'README.md', name: 'README.md', type: 'blob', size: 20 },
    { path: 'app.py', name: 'app.py', type: 'blob', size: 30 },
  ],
}

const fileB: FileContentResponse = {
  owner: 'pallets',
  repo: 'flask',
  branch: 'main',
  path: 'README.md',
  name: 'README.md',
  size: 20,
  language: 'markdown',
  encoding: 'utf-8',
  is_binary: false,
  content: '# Cached File B',
  message: null,
}

const fileA: FileContentResponse = {
  owner: 'pallets',
  repo: 'flask',
  branch: 'main',
  path: 'app.py',
  name: 'app.py',
  size: 30,
  language: 'python',
  encoding: 'utf-8',
  is_binary: false,
  content: 'print("Slow File A")',
  message: null,
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('PR Sentinel Dashboard', () => {
  it('validates invalid GitHub repository URLs before calling the backend', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) {
        return Promise.resolve(jsonResponse({ detail: 'Authentication required.' }, 401))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })
    const user = userEvent.setup()

    render(<App />)
    await screen.findByText('API Online')

    const input = screen.getByLabelText('GitHub repository URL')
    await user.type(input, 'http://github.com/pallets/flask')
    await user.click(screen.getByRole('button', { name: /analyze repository/i }))

    expect(
      await screen.findByText(/only https urls are supported/i),
    ).toBeInTheDocument()
    const githubCalls = fetchMock.mock.calls.filter(([input]) =>
      String(input).includes('/api/github/'),
    )
    expect(githubCalls).toHaveLength(0)
  })

  it('shows loading state and renders repository metadata after analysis', async () => {
    const repoDeferred = createDeferred<Response>()

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) {
        return Promise.resolve(jsonResponse({ detail: 'Authentication required.' }, 401))
      }
      if (url.includes('/api/github/repository')) return repoDeferred.promise
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    render(<App />)

    const input = screen.getByLabelText('GitHub repository URL')
    await user.type(input, 'https://github.com/pallets/flask')
    await user.click(screen.getByRole('button', { name: /analyze repository/i }))

    expect(screen.getByRole('button', { name: /analyzing/i })).toBeDisabled()

    await act(async () => {
      repoDeferred.resolve(jsonResponse(mockRepo))
    })

    expect(await screen.findByText('The Python micro framework.')).toBeInTheDocument()
    expect(screen.getByText('73,660')).toBeInTheDocument()
    expect(screen.getByText('17,366')).toBeInTheDocument()
    expect(screen.getByText('Python')).toBeInTheDocument()
    expect(screen.getByText('main')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /open on github/i })).toHaveAttribute(
      'href',
      'https://github.com/pallets/flask',
    )
    expect(await screen.findByText('README.md')).toBeInTheDocument()
    expect(screen.getByText('app.py')).toBeInTheDocument()
  })

  it('handles API errors gracefully and shows backend offline status', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.reject(new Error('network down'))
      if (url.includes('/api/auth/me')) {
        return Promise.resolve(jsonResponse({ detail: 'Authentication required.' }, 401))
      }
      if (url.includes('/api/github/repository')) {
        return Promise.resolve(jsonResponse({ detail: 'Repository not found.' }, 404))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    render(<App />)

    expect(await screen.findByText('API Offline')).toBeInTheDocument()

    const input = screen.getByLabelText('GitHub repository URL')
    await user.type(input, 'https://github.com/pallets/does-not-exist')
    await user.click(screen.getByRole('button', { name: /analyze repository/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Repository not found.')
  })

  it('keeps cached file B displayed when slow uncached file A resolves afterward', async () => {
    const fileADeferred = createDeferred<Response>()

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) return Promise.resolve(jsonResponse(mockHealth))
      if (url.includes('/api/auth/me')) {
        return Promise.resolve(jsonResponse({ detail: 'Authentication required.' }, 401))
      }
      if (url.includes('/api/github/repository')) return Promise.resolve(jsonResponse(mockRepo))
      if (url.includes('/api/github/tree')) return Promise.resolve(jsonResponse(mockTree))
      if (url.includes('path=README.md')) return Promise.resolve(jsonResponse(fileB))
      if (url.includes('path=app.py')) return fileADeferred.promise
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    render(<App />)

    await user.type(
      screen.getByLabelText('GitHub repository URL'),
      'https://github.com/pallets/flask',
    )
    await user.click(screen.getByRole('button', { name: /analyze repository/i }))

    const fileBButton = await screen.findByRole('button', { name: 'README.md' })
    const fileAButton = await screen.findByRole('button', { name: 'app.py' })

    // Prime cache with file B (README.md)
    await user.click(fileBButton)
    expect(await screen.findByText('# Cached File B')).toBeInTheDocument()

    // 1. Select uncached file A (app.py) — stays pending
    await user.click(fileAButton)
    expect(await screen.findByText('Loading source file...')).toBeInTheDocument()

    // 2. Quickly select cached file B (README.md)
    await user.click(fileBButton)
    expect(await screen.findByText('# Cached File B')).toBeInTheDocument()

    // 3. Let request A finish afterward
    await act(async () => {
      fileADeferred.resolve(jsonResponse(fileA))
    })

    // 4. Confirm file B remains displayed and file A does NOT overwrite it
    await waitFor(() => {
      expect(screen.getByText('# Cached File B')).toBeInTheDocument()
      expect(screen.queryByText(/Slow File A/)).not.toBeInTheDocument()
    })
  })

  it('polls backend health periodically and cleans up interval on unmount', async () => {
    vi.useFakeTimers()
    let healthCalls = 0

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/health')) {
        healthCalls += 1
        return Promise.resolve(jsonResponse(mockHealth))
      }
      if (url.includes('/api/auth/me')) {
        return Promise.resolve(jsonResponse({ detail: 'Authentication required.' }, 401))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const { unmount } = render(<App />)

    await act(async () => {
      await Promise.resolve()
    })
    expect(healthCalls).toBe(1)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000)
    })
    expect(healthCalls).toBe(2)

    unmount()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000)
    })
    expect(healthCalls).toBe(2)
  })
})

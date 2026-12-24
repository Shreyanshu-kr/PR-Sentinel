import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AuthControls from './AuthControls'
import { AuthProvider } from '../../context/AuthContext'
import { isValidAuthenticatedUser } from '../../services/authApi'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const mockUser = {
  user_id: '42',
  username: 'octocat',
  avatar_url: 'https://avatars.githubusercontent.com/u/42',
  csrf_token: 'csrf-memory-only-token',
}

afterEach(() => {
  vi.restoreAllMocks()
  window.localStorage.clear()
  window.sessionStorage.clear()
})

describe('AuthControls & AuthProvider', () => {
  it('shows Sign in with GitHub when /api/auth/me returns 401', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(jsonResponse({ detail: 'Authentication required.' }, 401))

    render(
      <AuthProvider>
        <AuthControls />
      </AuthProvider>,
    )

    expect(
      await screen.findByRole('button', { name: /sign in with github/i }),
    ).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/auth/me',
      expect.objectContaining({ method: 'GET', credentials: 'include' }),
    )
  })

  it('loads authenticated user, keeps CSRF token in memory only, and signs out with CSRF header', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = String(input)
      if (url.includes('/api/auth/me')) {
        return Promise.resolve(jsonResponse(mockUser))
      }
      if (url.includes('/api/auth/logout') && init?.method === 'POST') {
        return Promise.resolve(jsonResponse({ status: 'logged_out' }))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    render(
      <AuthProvider>
        <AuthControls />
      </AuthProvider>,
    )

    expect(await screen.findByText('octocat')).toBeInTheDocument()
    // Must NEVER store tokens or session data in browser storage
    expect(window.localStorage.length).toBe(0)
    expect(window.sessionStorage.length).toBe(0)

    await user.click(screen.getByRole('button', { name: /sign out/i }))

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /sign in with github/i }),
      ).toBeInTheDocument()
    })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/auth/logout',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({
          'X-CSRF-Token': 'csrf-memory-only-token',
        }),
      }),
    )
  })

  it('shows error state with retry when auth check fails', async () => {
    let calls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => {
      calls += 1
      if (calls === 1) {
        return Promise.resolve(jsonResponse({ detail: 'Service unavailable' }, 503))
      }
      return Promise.resolve(jsonResponse({ detail: 'Authentication required.' }, 401))
    })

    const user = userEvent.setup()
    render(
      <AuthProvider>
        <AuthControls />
      </AuthProvider>,
    )

    expect(await screen.findByText('Auth unavailable')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /retry/i }))

    expect(
      await screen.findByRole('button', { name: /sign in with github/i }),
    ).toBeInTheDocument()
  })

  it.each([
    ['403', () => Promise.resolve(jsonResponse({ detail: 'Invalid CSRF token.' }, 403))],
    ['500', () => Promise.resolve(jsonResponse({ detail: 'Internal error' }, 500))],
    ['network error', () => Promise.reject(new Error('network down'))],
  ])('shows accessible alert on logout %s, preserves session, and allows retry', async (_label, failFn) => {
    let attempt = 0
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = String(input)
      if (url.includes('/api/auth/me')) {
        return Promise.resolve(jsonResponse(mockUser))
      }
      if (url.includes('/api/auth/logout') && init?.method === 'POST') {
        attempt += 1
        if (attempt === 1) return failFn()
        return Promise.resolve(jsonResponse({ status: 'logged_out' }))
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`))
    })

    const user = userEvent.setup()
    render(
      <AuthProvider>
        <AuthControls />
      </AuthProvider>,
    )

    expect(await screen.findByText('octocat')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /sign out/i }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Unable to sign out. Please try again.')
    expect(screen.getByText('octocat')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /sign out/i })).toBeEnabled()

    // Retry succeeds, clears alert, and signs out using CSRF header + credentials
    await user.click(screen.getByRole('button', { name: /sign out/i }))
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /sign in with github/i })).toBeInTheDocument()
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    const logoutCalls = fetchMock.mock.calls.filter(([url]) =>
      String(url).includes('/api/auth/logout'),
    )
    expect(logoutCalls).toHaveLength(2)
    for (const [, init] of logoutCalls) {
      expect(init?.method).toBe('POST')
      expect(init?.credentials).toBe('include')
      expect(init?.headers).toEqual(
        expect.objectContaining({ 'X-CSRF-Token': 'csrf-memory-only-token' }),
      )
    }
  })

  it('rejects malformed authentication responses without authenticating', async () => {
    expect(isValidAuthenticatedUser(null)).toBe(false)
    expect(isValidAuthenticatedUser({})).toBe(false)
    expect(isValidAuthenticatedUser({ user_id: '1', username: 'a' })).toBe(false) // missing csrf_token
    expect(isValidAuthenticatedUser({ username: 'a', csrf_token: 'c' })).toBe(false) // missing user_id
    expect(isValidAuthenticatedUser({ user_id: '1', csrf_token: 'c' })).toBe(false) // missing username
    expect(
      isValidAuthenticatedUser({ user_id: 123, username: 'a', csrf_token: 'c' }),
    ).toBe(false) // wrong type

    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response('not-json', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )

    render(
      <AuthProvider>
        <AuthControls />
      </AuthProvider>,
    )

    expect(await screen.findByText('Auth unavailable')).toBeInTheDocument()
    expect(screen.queryByText('octocat')).not.toBeInTheDocument()
  })

  it('navigates to /api/auth/login when Sign in with GitHub is clicked', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      jsonResponse({ detail: 'Authentication required.' }, 401),
    )
    const assignMock = vi.fn()
    const originalLocation = window.location
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...originalLocation, assign: assignMock },
    })

    try {
      const user = userEvent.setup()
      render(
        <AuthProvider>
          <AuthControls />
        </AuthProvider>,
      )

      const signIn = await screen.findByRole('button', { name: /sign in with github/i })
      await user.click(signIn)
      expect(assignMock).toHaveBeenCalledWith('/api/auth/login')
    } finally {
      Object.defineProperty(window, 'location', {
        configurable: true,
        value: originalLocation,
      })
    }
  })

  it.each([
    ['https://avatars.githubusercontent.com/u/42', true],
    ['http://avatars.githubusercontent.com/u/42', false],
    ['javascript:alert(1)', false],
    ['not-a-valid-url', false],
  ])('handles avatar URL %s safely', async (avatarUrl, shouldRenderImg) => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      jsonResponse({ ...mockUser, avatar_url: avatarUrl }),
    )

    render(
      <AuthProvider>
        <AuthControls />
      </AuthProvider>,
    )

    expect(await screen.findByText('octocat')).toBeInTheDocument()
    const img = screen.queryByRole('img', { name: /octocat avatar/i })
    if (shouldRenderImg) {
      expect(img).toBeInTheDocument()
      expect(img).toHaveAttribute('src', avatarUrl)
      expect(img).toHaveAttribute('referrerpolicy', 'no-referrer')
    } else {
      expect(img).not.toBeInTheDocument()
    }
  })
})

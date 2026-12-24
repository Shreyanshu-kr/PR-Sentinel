import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import {
  fetchCurrentUser,
  getGitHubLoginUrl,
  logoutCurrentUser,
} from '../services/authApi'
import type { AuthenticatedUser, AuthStatus } from '../types/auth'

interface AuthContextValue {
  status: AuthStatus
  user: AuthenticatedUser | null
  csrfToken: string | null
  error: string | null
  login: () => void
  logout: () => Promise<void>
  refreshSession: () => Promise<void>
  clearAuthState: () => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading')
  const [user, setUser] = useState<AuthenticatedUser | null>(null)
  const [csrfToken, setCsrfToken] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const clearAuthState = useCallback(() => {
    setUser(null)
    setCsrfToken(null)
    setError(null)
    setStatus('unauthenticated')
  }, [])

  const refreshSession = useCallback(async (signal?: AbortSignal) => {
    setStatus('loading')
    setError(null)
    try {
      const current = await fetchCurrentUser(signal)
      if (signal?.aborted) return
      if (current === null) {
        setUser(null)
        setCsrfToken(null)
        setStatus('unauthenticated')
      } else {
        setUser(current)
        setCsrfToken(current.csrf_token)
        setStatus('authenticated')
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      if (signal?.aborted) return
      setUser(null)
      setCsrfToken(null)
      setError(
        err instanceof Error ? err.message : 'Unable to verify authentication status.',
      )
      setStatus('error')
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void refreshSession(controller.signal)
    return () => {
      controller.abort()
    }
  }, [refreshSession])

  const login = useCallback(() => {
    window.location.assign(getGitHubLoginUrl())
  }, [])

  const logout = useCallback(async () => {
    if (!csrfToken) {
      clearAuthState()
      return
    }
    setError(null)
    try {
      await logoutCurrentUser(csrfToken)
      clearAuthState()
    } catch {
      setError('Unable to sign out. Please try again.')
    }
  }, [csrfToken, clearAuthState])

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      csrfToken,
      error,
      login,
      logout,
      refreshSession: () => refreshSession(),
      clearAuthState,
    }),
    [status, user, csrfToken, error, login, logout, refreshSession, clearAuthState],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth must be used within an AuthProvider.')
  }
  return ctx
}

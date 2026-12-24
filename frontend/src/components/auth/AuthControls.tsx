import { useState } from 'react'
import { LogIn, LogOut, RefreshCw, User } from 'lucide-react'
import { useAuth } from '../../context/AuthContext'

function isSafeAvatarUrl(url: string | null): url is string {
  if (!url) return false
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'https:'
  } catch {
    return false
  }
}

export default function AuthControls() {
  const { status, user, error, login, logout, refreshSession } = useAuth()
  const [signingOut, setSigningOut] = useState(false)

  const handleLogout = async () => {
    setSigningOut(true)
    try {
      await logout()
    } finally {
      setSigningOut(false)
    }
  }

  if (status === 'loading') {
    return (
      <div className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 text-xs text-slate-400">
        Checking session...
      </div>
    )
  }

  if (status === 'error') {
    return (
      <div className="flex items-center gap-2">
        <span className="hidden text-xs text-amber-300 sm:inline" title={error ?? undefined}>
          Auth unavailable
        </span>
        <button
          type="button"
          onClick={() => void refreshSession()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-200 transition hover:bg-slate-800"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </button>
      </div>
    )
  }

  if (status === 'authenticated' && user) {
    return (
      <div className="flex flex-col items-end gap-1">
        <div className="flex items-center gap-2">
          <div className="inline-flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 text-xs text-slate-200">
            {isSafeAvatarUrl(user.avatar_url) ? (
              <img
                src={user.avatar_url}
                alt={`${user.username} avatar`}
                className="h-4 w-4 rounded-full"
                referrerPolicy="no-referrer"
              />
            ) : (
              <User className="h-3.5 w-3.5 text-slate-400" />
            )}
            <span className="max-w-[120px] truncate font-medium">{user.username}</span>
          </div>
          <button
            type="button"
            onClick={() => void handleLogout()}
            disabled={signingOut}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-200 transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <LogOut className="h-3.5 w-3.5" />
            {signingOut ? 'Signing out...' : 'Sign out'}
          </button>
        </div>
        {error && (
          <p role="alert" className="text-xs text-rose-300">
            {error}
          </p>
        )}
      </div>
    )
  }

  return (
    <button
      type="button"
      onClick={login}
      className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1 text-xs font-medium text-indigo-200 transition hover:bg-indigo-500/25"
    >
      <LogIn className="h-3.5 w-3.5" />
      Sign in with GitHub
    </button>
  )
}

export interface AuthenticatedUser {
  user_id: string
  username: string
  avatar_url: string | null
  csrf_token: string
}

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated' | 'error'

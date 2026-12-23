from typing import Optional

from pydantic import BaseModel


class AuthenticatedUser(BaseModel):
    """Authenticated GitHub user profile and session-bound CSRF token.

    Never includes the session ID or any GitHub OAuth access token.
    """

    user_id: str
    username: str
    avatar_url: Optional[str] = None
    csrf_token: str

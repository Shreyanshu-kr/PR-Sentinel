from typing import Optional

from pydantic import BaseModel


class AuthenticatedUser(BaseModel):
    """Minimal authenticated GitHub user profile exposed to the frontend.

    Never includes the session ID or any GitHub OAuth access token.
    """

    user_id: str
    username: str
    avatar_url: Optional[str] = None

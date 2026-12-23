from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class OAuthStateRecord:
    """Short-lived server-side record validating OAuth callback state & PKCE verifier."""

    code_verifier: str
    redirect_to: str
    created_at: float
    expires_at: float


@dataclass(frozen=True)
class SessionRecord:
    """Authenticated user session stored strictly on the backend."""

    session_id: str
    user_id: str
    username: str
    avatar_url: Optional[str]
    csrf_token: str
    created_at: float
    expires_at: float


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of a rate-limit or daily-quota check."""

    allowed: bool
    count: int
    limit: int
    retry_after_seconds: int


@dataclass(frozen=True)
class LeaseResult:
    """Outcome of acquiring a concurrency lease."""

    acquired: bool
    lease_id: Optional[str]
    active_count: int
    limit: int


class SecurityStore(ABC):
    """Abstract store for sessions, OAuth state, rate limits, quotas, and leases.

    Designed so both InMemorySecurityStore (single-worker dev/tests) and a future
    RedisSecurityStore (multi-worker production) share the same atomic contract.
    """

    @abstractmethod
    def save_oauth_state(
        self,
        state: str,
        record: OAuthStateRecord,
        ttl_seconds: int,
    ) -> None:
        """Persist a short-lived OAuth state entry with TTL."""

    @abstractmethod
    def consume_oauth_state(self, state: str) -> Optional[OAuthStateRecord]:
        """Atomically fetch and delete an OAuth state entry (single-use)."""

    @abstractmethod
    def create_session(self, record: SessionRecord, ttl_seconds: int) -> None:
        """Persist an authenticated session with TTL."""

    @abstractmethod
    def get_session(self, session_id: str) -> Optional[SessionRecord]:
        """Return an active (non-expired) session or None."""

    @abstractmethod
    def delete_session(self, session_id: str) -> None:
        """Delete a session immediately (logout/revocation)."""

    @abstractmethod
    def check_rate_limit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        """Atomically check and increment a fixed-window rate limit counter."""

    @abstractmethod
    def check_and_increment_daily_quota(
        self,
        key: str,
        limit: int,
        amount: int = 1,
    ) -> RateLimitResult:
        """Atomically check and increment a UTC daily quota counter."""

    @abstractmethod
    def acquire_concurrency_lease(
        self,
        key: str,
        limit: int,
        ttl_seconds: int,
    ) -> LeaseResult:
        """Atomically acquire a TTL-bounded concurrency lease if below limit."""

    @abstractmethod
    def renew_concurrency_lease(
        self,
        key: str,
        lease_id: str,
        ttl_seconds: int,
    ) -> bool:
        """Atomically extend an active lease's TTL if and only if owned by lease_id."""

    @abstractmethod
    def release_concurrency_lease(self, key: str, lease_id: str) -> None:
        """Release a previously acquired concurrency lease (idempotent).

        The unguessable lease_id serves as the ownership capability; callers
        cannot release another request's lease without matching it.
        """

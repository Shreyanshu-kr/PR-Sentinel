import logging
import threading
from collections.abc import Callable, Iterator
from typing import Optional

from fastapi import Depends, HTTPException, Request

from app.core.config import settings
from app.security.dependencies import (
    get_security_store,
    require_csrf_protected_session,
)
from app.security.store import SecurityStore, SessionRecord

logger = logging.getLogger(__name__)

GEMINI_DAILY_BUDGET_KEY = "gemini:global"
GLOBAL_REVIEW_LEASE_KEY = "lease:review:global"
RATE_LIMIT_WINDOW_SECONDS = 60

ERROR_RATE_LIMIT = "rate_limit_exceeded"
ERROR_DAILY_QUOTA = "daily_quota_exceeded"
ERROR_CONCURRENCY_LIMIT = "concurrency_limit_exceeded"
ERROR_GEMINI_BUDGET = "gemini_daily_budget_exceeded"


def get_client_ip(request: Request) -> str:
    """Return the trusted immediate client IP address.

    Deliberately ignores client-controlled headers such as X-Forwarded-For,
    X-Forwarded-Host, Forwarded, and Referer. Falls back to a shared
    'unknown' bucket if request.client.host is unavailable so rate limits
    cannot be bypassed.
    """
    client = request.client
    if client is None or not client.host or not client.host.strip():
        return "unknown"
    return client.host.strip()


def raise_too_many_requests(
    *,
    error_code: str,
    detail: str,
    retry_after_seconds: int,
) -> None:
    """Raise a consistent HTTP 429 response with a safe Retry-After header."""
    retry_after = max(1, int(retry_after_seconds))
    raise HTTPException(
        status_code=429,
        detail=detail,
        headers={
            "Retry-After": str(retry_after),
            "X-Error-Code": error_code,
        },
    )


class LeaseGuard:
    """Thread-safe coordinator serializing lease loss against dispatch authorization.

    Uses a single threading.Lock so mark_lost() and authorize_dispatch() are
    strictly mutually exclusive. Callbacks passed to authorize_dispatch() must
    only mutate local in-memory state and must never perform I/O or locking.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lost = False

    def mark_lost(self) -> None:
        with self._lock:
            self._lost = True

    def is_lost(self) -> bool:
        with self._lock:
            return self._lost

    def authorize_dispatch(
        self,
        on_authorized: Optional[Callable[[], None]] = None,
    ) -> bool:
        """Atomically authorize one outbound dispatch if lease ownership is still held."""
        with self._lock:
            if self._lost:
                return False
            if on_authorized is not None:
                on_authorized()
            return True


class ManagedLeaseHeartbeat:
    """Managed background heartbeat renewing active concurrency leases.

    Uses a single daemon thread per admitted synchronous review request with a
    deterministic threading.Event shutdown, per-lease lost-ownership tracking,
    and safe join semantics that never discard a still-running thread reference.
    """

    def __init__(
        self,
        store: SecurityStore,
        leases: list[tuple[str, str]],
        ttl_seconds: int,
        interval_seconds: Optional[float] = None,
    ) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._renew_lock = threading.Lock()
        self._active_leases: list[tuple[str, str]] = list(leases)
        self._ttl_seconds = ttl_seconds
        default_interval = max(0.05, ttl_seconds / 3.0)
        self._interval = interval_seconds if interval_seconds is not None else default_interval
        self._stop_event = threading.Event()
        self.lease_guard = LeaseGuard()
        self.lease_lost = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None or not self._active_leases or self._stop_event.is_set():
                return
            self._thread = threading.Thread(
                target=self._run,
                name="pr-sentinel-lease-heartbeat",
                daemon=True,
            )
            self._thread.start()

    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        while not self._stop_event.wait(self._interval):
            with self._lock:
                snapshot = list(self._active_leases)
            if not snapshot:
                return

            lost: set[tuple[str, str]] = set()
            for key, lease_id in snapshot:
                with self._renew_lock:
                    if self._stop_event.is_set():
                        return
                    try:
                        renewed = self._store.renew_concurrency_lease(
                            key=key,
                            lease_id=lease_id,
                            ttl_seconds=self._ttl_seconds,
                        )
                    except Exception:
                        # Never crash the heartbeat thread on transient store errors.
                        logger.warning(
                            "Transient failure renewing concurrency lease; will retry while active."
                        )
                        continue

                if not renewed:
                    lost.add((key, lease_id))
                    self.lease_guard.mark_lost()
                    self.lease_lost.set()

            if lost:
                with self._lock:
                    self._active_leases = [
                        entry for entry in self._active_leases if entry not in lost
                    ]
                    if not self._active_leases:
                        return

    def stop(self, timeout: float = 2.0) -> bool:
        """Signal shutdown and wait for thread termination.

        Returns True when the heartbeat thread has terminated (or was never started).
        Never clears the thread reference while the thread is still alive.
        """
        self._stop_event.set()
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        if thread.is_alive():
            thread.join(timeout=timeout)
        if thread.is_alive():
            logger.warning(
                "Lease heartbeat thread did not terminate within %.2fs timeout.",
                timeout,
            )
            return False
        with self._lock:
            if self._thread is thread:
                self._thread = None
        return True


def enforce_github_rate_limit(
    request: Request,
    store: SecurityStore = Depends(get_security_store),
) -> None:
    """Apply per-IP rate limiting to public /api/github/* endpoints."""
    if request.method == "OPTIONS":
        return
    client_ip = get_client_ip(request)
    result = store.check_rate_limit(
        key=f"rl:github:ip:{client_ip}",
        limit=settings.rate_limit_github_per_minute,
        window_seconds=RATE_LIMIT_WINDOW_SECONDS,
    )
    if not result.allowed:
        raise_too_many_requests(
            error_code=ERROR_RATE_LIMIT,
            detail="Too many GitHub API requests. Please wait and try again.",
            retry_after_seconds=result.retry_after_seconds,
        )


def enforce_auth_rate_limit(
    request: Request,
    store: SecurityStore = Depends(get_security_store),
) -> None:
    """Apply per-IP rate limiting to /api/auth/* endpoints."""
    if request.method == "OPTIONS":
        return
    client_ip = get_client_ip(request)
    result = store.check_rate_limit(
        key=f"rl:auth:ip:{client_ip}",
        limit=settings.rate_limit_auth_per_minute,
        window_seconds=RATE_LIMIT_WINDOW_SECONDS,
    )
    if not result.allowed:
        raise_too_many_requests(
            error_code=ERROR_RATE_LIMIT,
            detail="Too many authentication requests. Please wait and try again.",
            retry_after_seconds=result.retry_after_seconds,
        )


def _admit_review_request(
    *,
    store: SecurityStore,
    session_record: SessionRecord,
    review_kind: str,
    per_minute_limit: int,
    daily_quota_limit: int,
    request: Optional[Request] = None,
) -> Iterator[SessionRecord]:
    """Enforce rate limit -> user lease -> global lease -> daily quota with guaranteed cleanup."""
    user_id = session_record.user_id

    # 1. Per-user review rate limit (per minute)
    rl_result = store.check_rate_limit(
        key=f"rl:review:{review_kind}:user:{user_id}",
        limit=per_minute_limit,
        window_seconds=RATE_LIMIT_WINDOW_SECONDS,
    )
    if not rl_result.allowed:
        raise_too_many_requests(
            error_code=ERROR_RATE_LIMIT,
            detail="Review rate limit exceeded. Please wait and try again.",
            retry_after_seconds=rl_result.retry_after_seconds,
        )

    ttl_seconds = settings.review_lease_ttl_seconds
    user_lease_key = f"lease:review:user:{user_id}"

    # 2. Per-user concurrency lease
    user_lease = store.acquire_concurrency_lease(
        key=user_lease_key,
        limit=settings.max_concurrent_reviews_per_user,
        ttl_seconds=ttl_seconds,
    )
    if not user_lease.acquired or user_lease.lease_id is None:
        raise_too_many_requests(
            error_code=ERROR_CONCURRENCY_LIMIT,
            detail="Too many concurrent reviews for your account. Please wait for an active review to finish.",
            retry_after_seconds=5,
        )

    global_lease_id: Optional[str] = None
    heartbeat: Optional[ManagedLeaseHeartbeat] = None
    try:
        # 3. Global concurrency lease
        global_lease = store.acquire_concurrency_lease(
            key=GLOBAL_REVIEW_LEASE_KEY,
            limit=settings.max_concurrent_reviews_global,
            ttl_seconds=ttl_seconds,
        )
        if not global_lease.acquired or global_lease.lease_id is None:
            raise_too_many_requests(
                error_code=ERROR_CONCURRENCY_LIMIT,
                detail="The review service is currently at capacity. Please try again shortly.",
                retry_after_seconds=5,
            )
        global_lease_id = global_lease.lease_id

        # 4. Daily user quota consumption (only after rate limit and leases succeed)
        quota_result = store.check_and_increment_daily_quota(
            key=f"quota:review:{review_kind}:user:{user_id}",
            limit=daily_quota_limit,
            amount=1,
        )
        if not quota_result.allowed:
            raise_too_many_requests(
                error_code=ERROR_DAILY_QUOTA,
                detail="Daily review quota exceeded. Please try again after UTC midnight.",
                retry_after_seconds=quota_result.retry_after_seconds,
            )

        # 5. Start managed lease heartbeat for long-running reviews
        heartbeat = ManagedLeaseHeartbeat(
            store=store,
            leases=[
                (user_lease_key, user_lease.lease_id),
                (GLOBAL_REVIEW_LEASE_KEY, global_lease_id),
            ],
            ttl_seconds=ttl_seconds,
        )
        if request is not None:
            request.state.review_lease_guard = heartbeat.lease_guard
            request.state.review_lease_lost = heartbeat.lease_lost
        heartbeat.start()

        yield session_record
    finally:
        heartbeat_stopped = True
        if heartbeat is not None:
            heartbeat_stopped = heartbeat.stop()
        if heartbeat_stopped:
            if global_lease_id is not None:
                store.release_concurrency_lease(GLOBAL_REVIEW_LEASE_KEY, global_lease_id)
            store.release_concurrency_lease(user_lease_key, user_lease.lease_id)
        else:
            logger.warning(
                "Skipping immediate lease release because heartbeat thread is still running."
            )


def require_file_review_admission(
    request: Request,
    session_record: SessionRecord = Depends(require_csrf_protected_session),
    store: SecurityStore = Depends(get_security_store),
) -> Iterator[SessionRecord]:
    """Admission gate for POST /api/review/file after Auth + Origin + CSRF."""
    yield from _admit_review_request(
        store=store,
        session_record=session_record,
        review_kind="file",
        per_minute_limit=settings.rate_limit_file_reviews_per_minute,
        daily_quota_limit=settings.daily_quota_file_reviews,
        request=request,
    )


def require_repo_review_admission(
    request: Request,
    session_record: SessionRecord = Depends(require_csrf_protected_session),
    store: SecurityStore = Depends(get_security_store),
) -> Iterator[SessionRecord]:
    """Admission gate for POST /api/review/repository after Auth + Origin + CSRF."""
    yield from _admit_review_request(
        store=store,
        session_record=session_record,
        review_kind="repo",
        per_minute_limit=settings.rate_limit_repo_reviews_per_minute,
        daily_quota_limit=settings.daily_quota_repo_reviews,
        request=request,
    )

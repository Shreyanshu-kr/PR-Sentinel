import math
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.security.store import (
    BudgetReservationRecord,
    BudgetReservationResult,
    LeaseResult,
    OAuthStateRecord,
    RateLimitResult,
    SecurityStore,
    SessionRecord,
)


class InMemorySecurityStore(SecurityStore):
    """Thread-safe single-process SecurityStore for local dev and automated tests.

    WARNING: Do NOT use InMemorySecurityStore for multi-worker production deployments.
    Each worker process would maintain isolated counters and sessions.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.time,
        prune_threshold: int = 1000,
    ) -> None:
        if prune_threshold <= 0:
            raise ValueError("prune_threshold must be positive")
        self._clock = clock
        self._prune_threshold = prune_threshold
        self._lock = threading.RLock()
        self._oauth_states: dict[str, tuple[OAuthStateRecord, float]] = {}
        self._sessions: dict[str, tuple[SessionRecord, float]] = {}
        # key -> (window_end_epoch, count)
        self._rate_limits: dict[str, tuple[float, int]] = {}
        # f"{utc_day}:{key}" -> (reset_epoch, count)
        self._daily_quotas: dict[str, tuple[float, int]] = {}
        # reservation_id -> BudgetReservationRecord (same-day records kept for idempotency)
        self._budget_reservations: dict[str, BudgetReservationRecord] = {}
        # key -> {lease_id: expires_at_epoch}
        self._leases: dict[str, dict[str, float]] = {}

    def _now(self) -> float:
        return self._clock()

    def _utc_day_bucket(self, now: float) -> tuple[str, float]:
        dt = datetime.fromtimestamp(now, tz=timezone.utc)
        day_str = dt.strftime("%Y-%m-%d")
        next_midnight = datetime(
            dt.year, dt.month, dt.day, tzinfo=timezone.utc
        ) + timedelta(days=1)
        return day_str, next_midnight.timestamp()

    def _prune_expired_leases(self, key: str, now: float) -> dict[str, float]:
        active = self._leases.get(key)
        if not active:
            return {}
        expired_ids = [lid for lid, exp in active.items() if exp <= now]
        for lid in expired_ids:
            del active[lid]
        if not active:
            self._leases.pop(key, None)
            return {}
        return active

    def _prune_expired_oauth_states(self, now: float) -> None:
        if len(self._oauth_states) < self._prune_threshold:
            return
        expired = [
            state
            for state, (rec, exp) in self._oauth_states.items()
            if exp <= now or rec.expires_at <= now
        ]
        for state in expired:
            del self._oauth_states[state]

    def _prune_expired_sessions(self, now: float) -> None:
        if len(self._sessions) < self._prune_threshold:
            return
        expired = [
            sid
            for sid, (rec, exp) in self._sessions.items()
            if exp <= now or rec.expires_at <= now
        ]
        for sid in expired:
            del self._sessions[sid]

    def _prune_expired_rate_limits(self, now: float) -> None:
        if len(self._rate_limits) < self._prune_threshold:
            return
        expired = [
            key
            for key, (window_end, _) in self._rate_limits.items()
            if window_end <= now
        ]
        for key in expired:
            del self._rate_limits[key]

    def save_oauth_state(
        self,
        state: str,
        record: OAuthStateRecord,
        ttl_seconds: int,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        with self._lock:
            now = self._now()
            self._prune_expired_oauth_states(now)
            self._oauth_states[state] = (record, now + ttl_seconds)

    def consume_oauth_state(self, state: str) -> Optional[OAuthStateRecord]:
        with self._lock:
            entry = self._oauth_states.pop(state, None)
            if entry is None:
                return None
            record, expires_at = entry
            if expires_at <= self._now() or record.expires_at <= self._now():
                return None
            return record

    def create_session(self, record: SessionRecord, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        with self._lock:
            now = self._now()
            self._prune_expired_sessions(now)
            self._sessions[record.session_id] = (record, now + ttl_seconds)

    def get_session(self, session_id: str) -> Optional[SessionRecord]:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                return None
            record, expires_at = entry
            now = self._now()
            if expires_at <= now or record.expires_at <= now:
                self._sessions.pop(session_id, None)
                return None
            return record

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def check_rate_limit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        if limit <= 0 or window_seconds <= 0:
            raise ValueError("limit and window_seconds must be positive")
        with self._lock:
            now = self._now()
            self._prune_expired_rate_limits(now)
            entry = self._rate_limits.get(key)
            if entry is None or entry[0] <= now:
                window_end = now + window_seconds
                count = 1
                self._rate_limits[key] = (window_end, count)
                return RateLimitResult(
                    allowed=True,
                    count=count,
                    limit=limit,
                    retry_after_seconds=0,
                )

            window_end, count = entry
            if count >= limit:
                retry_after = max(1, math.ceil(window_end - now))
                return RateLimitResult(
                    allowed=False,
                    count=count,
                    limit=limit,
                    retry_after_seconds=retry_after,
                )

            new_count = count + 1
            self._rate_limits[key] = (window_end, new_count)
            return RateLimitResult(
                allowed=True,
                count=new_count,
                limit=limit,
                retry_after_seconds=0,
            )

    def check_and_increment_daily_quota(
        self,
        key: str,
        limit: int,
        amount: int = 1,
    ) -> RateLimitResult:
        if limit <= 0 or amount <= 0:
            raise ValueError("limit and amount must be positive")
        with self._lock:
            now = self._now()
            day_str, reset_epoch = self._utc_day_bucket(now)
            bucket_key = f"{day_str}:{key}"

            # Clean stale entries from prior UTC days for this store
            stale = [k for k, (exp, _) in self._daily_quotas.items() if exp <= now]
            for stale_key in stale:
                del self._daily_quotas[stale_key]

            _, current = self._daily_quotas.get(bucket_key, (reset_epoch, 0))
            if current + amount > limit:
                retry_after = max(1, math.ceil(reset_epoch - now))
                return RateLimitResult(
                    allowed=False,
                    count=current,
                    limit=limit,
                    retry_after_seconds=retry_after,
                )

            new_count = current + amount
            self._daily_quotas[bucket_key] = (reset_epoch, new_count)
            return RateLimitResult(
                allowed=True,
                count=new_count,
                limit=limit,
                retry_after_seconds=0,
            )

    def acquire_concurrency_lease(
        self,
        key: str,
        limit: int,
        ttl_seconds: int,
    ) -> LeaseResult:
        if limit <= 0 or ttl_seconds <= 0:
            raise ValueError("limit and ttl_seconds must be positive")
        with self._lock:
            now = self._now()
            active = self._prune_expired_leases(key, now)
            if len(active) >= limit:
                return LeaseResult(
                    acquired=False,
                    lease_id=None,
                    active_count=len(active),
                    limit=limit,
                )

            lease_id = secrets.token_urlsafe(16)
            if key not in self._leases:
                self._leases[key] = {}
            self._leases[key][lease_id] = now + ttl_seconds
            return LeaseResult(
                acquired=True,
                lease_id=lease_id,
                active_count=len(self._leases[key]),
                limit=limit,
            )

    def renew_concurrency_lease(
        self,
        key: str,
        lease_id: str,
        ttl_seconds: int,
    ) -> bool:
        """Atomically extend an active lease if and only if owned by lease_id."""
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        with self._lock:
            now = self._now()
            active = self._prune_expired_leases(key, now)
            if lease_id not in active:
                return False
            active[lease_id] = now + ttl_seconds
            return True

    def release_concurrency_lease(self, key: str, lease_id: str) -> None:
        """Release a concurrency lease matching lease_id (idempotent).

        The unguessable lease_id serves as the ownership capability; callers
        cannot release another request's lease without matching it.
        """
        with self._lock:
            active = self._leases.get(key)
            if not active:
                return
            active.pop(lease_id, None)
            if not active:
                self._leases.pop(key, None)

    def _prune_stale_budget_entries(self, now: float) -> None:
        stale_quotas = [k for k, (exp, _) in self._daily_quotas.items() if exp <= now]
        for stale_key in stale_quotas:
            del self._daily_quotas[stale_key]
        stale_reservations = [
            rid
            for rid, rec in self._budget_reservations.items()
            if rec.expires_at <= now
        ]
        for rid in stale_reservations:
            del self._budget_reservations[rid]

    def reserve_gemini_budget(
        self,
        key: str,
        limit: int,
        reservation_id: Optional[str] = None,
    ) -> BudgetReservationResult:
        if limit <= 0:
            raise ValueError("limit must be positive")
        rid = reservation_id if reservation_id is not None else secrets.token_urlsafe(24)
        if not rid or not rid.strip():
            raise ValueError("reservation_id must be non-empty")
        with self._lock:
            now = self._now()
            day_str, reset_epoch = self._utc_day_bucket(now)
            self._prune_stale_budget_entries(now)

            bucket_key = f"{day_str}:{key}"
            _, current = self._daily_quotas.get(bucket_key, (reset_epoch, 0))

            # Reject duplicate reservation IDs without incrementing usage twice
            if rid in self._budget_reservations:
                return BudgetReservationResult(
                    allowed=False,
                    reservation=None,
                    used=current,
                    limit=limit,
                    retry_after_seconds=0,
                    day_bucket=day_str,
                )

            if current + 1 > limit:
                retry_after = max(1, math.ceil(reset_epoch - now))
                return BudgetReservationResult(
                    allowed=False,
                    reservation=None,
                    used=current,
                    limit=limit,
                    retry_after_seconds=retry_after,
                    day_bucket=day_str,
                )

            new_count = current + 1
            self._daily_quotas[bucket_key] = (reset_epoch, new_count)
            record = BudgetReservationRecord(
                reservation_id=rid,
                key=key,
                day_bucket=day_str,
                status="RESERVED",
                expires_at=reset_epoch,
            )
            self._budget_reservations[rid] = record
            return BudgetReservationResult(
                allowed=True,
                reservation=record,
                used=new_count,
                limit=limit,
                retry_after_seconds=0,
                day_bucket=day_str,
            )

    def settle_gemini_budget(self, reservation_id: str) -> bool:
        with self._lock:
            rec = self._budget_reservations.get(reservation_id)
            if rec is None or rec.status != "RESERVED":
                return False
            self._budget_reservations[reservation_id] = BudgetReservationRecord(
                reservation_id=rec.reservation_id,
                key=rec.key,
                day_bucket=rec.day_bucket,
                status="SETTLED",
                expires_at=rec.expires_at,
            )
            return True

    def refund_gemini_budget(self, reservation_id: str) -> bool:
        with self._lock:
            rec = self._budget_reservations.get(reservation_id)
            if rec is None or rec.status != "RESERVED":
                return False

            now = self._now()
            current_day, _ = self._utc_day_bucket(now)

            # Always mark REFUNDED so duplicate refunds are impossible
            self._budget_reservations[reservation_id] = BudgetReservationRecord(
                reservation_id=rec.reservation_id,
                key=rec.key,
                day_bucket=rec.day_bucket,
                status="REFUNDED",
                expires_at=rec.expires_at,
            )

            # Never decrement the current day's budget for a prior UTC day reservation
            if rec.day_bucket != current_day:
                return False

            bucket_key = f"{rec.day_bucket}:{rec.key}"
            entry = self._daily_quotas.get(bucket_key)
            if entry is not None:
                exp, count = entry
                self._daily_quotas[bucket_key] = (exp, max(0, count - 1))
            return True


@contextmanager
def hold_concurrency_lease(
    store: SecurityStore,
    key: str,
    limit: int,
    ttl_seconds: int,
) -> Iterator[LeaseResult]:
    """Context manager guaranteeing lease release even when an exception occurs."""
    lease = store.acquire_concurrency_lease(key, limit=limit, ttl_seconds=ttl_seconds)
    try:
        yield lease
    finally:
        if lease.acquired and lease.lease_id is not None:
            store.release_concurrency_lease(key, lease.lease_id)

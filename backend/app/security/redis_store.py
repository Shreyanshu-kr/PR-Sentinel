import json
import math
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlparse

import redis

from app.security.store import (
    BudgetReservationRecord,
    BudgetReservationResult,
    LeaseResult,
    OAuthStateRecord,
    RateLimitResult,
    SecurityStore,
    SessionRecord,
)

# Atomic Lua scripts executed on the Redis server using server time where applicable.
# Multi-key scripts operate on a single Redis instance (not Redis Cluster hash-slot sharded).

_LUA_CONSUME_OAUTH_STATE = """
local raw = redis.call('GET', KEYS[1])
if not raw then
  return nil
end
redis.call('DEL', KEYS[1])
return raw
"""

_LUA_CHECK_RATE_LIMIT = """
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local current = redis.call('GET', KEYS[1])
if not current then
  redis.call('SET', KEYS[1], 1, 'EX', window)
  return {1, 1, 0}
end
local count = tonumber(current)
if count >= limit then
  local ttl = redis.call('TTL', KEYS[1])
  if ttl < 1 then
    ttl = 1
  end
  return {0, count, ttl}
end
local updated = redis.call('INCR', KEYS[1])
if redis.call('TTL', KEYS[1]) < 0 then
  redis.call('EXPIRE', KEYS[1], window)
end
return {1, updated, 0}
"""

# Shared Lua helper converting Unix epoch seconds (from Redis TIME) to UTC
# calendar date YYYY-MM-DD, next UTC midnight epoch, and remaining TTL seconds.
# Uses Howard Hinnant's integer civil_from_days algorithm (no worker-clock drift).
_LUA_UTC_DAY_HELPER = """
local function utc_day_info(unix_sec)
  local days = math.floor(unix_sec / 86400)
  local sec_of_day = unix_sec - (days * 86400)
  local ttl_seconds = 86400 - sec_of_day
  if ttl_seconds < 1 then
    ttl_seconds = 1
  end
  local reset_epoch = (days + 1) * 86400

  local z = days + 719468
  local era = math.floor(z / 146097)
  local doe = z - era * 146097
  local yoe = math.floor(
    (doe - math.floor(doe / 1460) + math.floor(doe / 36524) - math.floor(doe / 146096)) / 365
  )
  local y = yoe + era * 400
  local doy = doe - (365 * yoe + math.floor(yoe / 4) - math.floor(yoe / 100))
  local mp = math.floor((5 * doy + 2) / 153)
  local d = doy - math.floor((153 * mp + 2) / 5) + 1
  local m = (mp < 10) and (mp + 3) or (mp - 9)
  if m <= 2 then
    y = y + 1
  end
  local day_str = string.format("%04d-%02d-%02d", y, m, d)
  return day_str, reset_epoch, ttl_seconds
end
"""

_LUA_CHECK_DAILY_QUOTA = _LUA_UTC_DAY_HELPER + """
local prefix = ARGV[1]
local key_name = ARGV[2]
local limit = tonumber(ARGV[3])
local amount = tonumber(ARGV[4])
local t = redis.call('TIME')
local now_sec = tonumber(t[1])
local day_str, _reset_epoch, ttl_seconds = utc_day_info(now_sec)
local bucket_key = prefix .. ':quota:' .. day_str .. ':' .. key_name

local current = tonumber(redis.call('GET', bucket_key) or '0')
if current + amount > limit then
  local ttl = redis.call('TTL', bucket_key)
  if ttl < 1 then
    ttl = ttl_seconds
  end
  return {0, current, ttl}
end
local updated = redis.call('INCRBY', bucket_key, amount)
if redis.call('TTL', bucket_key) < 0 then
  redis.call('EXPIRE', bucket_key, ttl_seconds)
end
return {1, updated, 0}
"""

_LUA_ACQUIRE_LEASE = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + (tonumber(t[2]) / 1000000.0)
local limit = tonumber(ARGV[1])
local ttl_seconds = tonumber(ARGV[2])
local lease_id = ARGV[3]
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
local active = redis.call('ZCARD', KEYS[1])
if active >= limit then
  return {0, active}
end
redis.call('ZADD', KEYS[1], now + ttl_seconds, lease_id)
redis.call('EXPIRE', KEYS[1], ttl_seconds + 60)
return {1, active + 1}
"""

_LUA_RENEW_LEASE = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + (tonumber(t[2]) / 1000000.0)
local ttl_seconds = tonumber(ARGV[1])
local lease_id = ARGV[2]
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
local score = redis.call('ZSCORE', KEYS[1], lease_id)
if not score then
  return 0
end
redis.call('ZADD', KEYS[1], now + ttl_seconds, lease_id)
redis.call('EXPIRE', KEYS[1], ttl_seconds + 60)
return 1
"""

_LUA_RELEASE_LEASE = """
redis.call('ZREM', KEYS[1], ARGV[1])
if redis.call('ZCARD', KEYS[1]) == 0 then
  redis.call('DEL', KEYS[1])
end
return 1
"""

_LUA_RESERVE_GEMINI_BUDGET = _LUA_UTC_DAY_HELPER + """
local prefix = ARGV[1]
local key_name = ARGV[2]
local limit = tonumber(ARGV[3])
local res_id = ARGV[4]

local t = redis.call('TIME')
local now_sec = tonumber(t[1])
local day_str, reset_epoch, ttl_seconds = utc_day_info(now_sec)
local count_key = prefix .. ':budget:count:' .. day_str .. ':' .. key_name

local current = tonumber(redis.call('GET', count_key) or '0')
if redis.call('EXISTS', KEYS[1]) == 1 then
  return {0, current, 0, day_str, tostring(reset_epoch)}
end
if current + 1 > limit then
  local ttl = redis.call('TTL', count_key)
  if ttl < 1 then
    ttl = ttl_seconds
  end
  return {0, current, ttl, day_str, tostring(reset_epoch)}
end
local updated = redis.call('INCR', count_key)
if redis.call('TTL', count_key) < 0 then
  redis.call('EXPIRE', count_key, ttl_seconds)
end
redis.call('HSET', KEYS[1],
  'reservation_id', res_id,
  'key', key_name,
  'day_bucket', day_str,
  'status', 'RESERVED',
  'expires_at', tostring(reset_epoch)
)
redis.call('EXPIRE', KEYS[1], ttl_seconds)
return {1, updated, 0, day_str, tostring(reset_epoch)}
"""

_LUA_SETTLE_GEMINI_BUDGET = """
local status = redis.call('HGET', KEYS[1], 'status')
if status ~= 'RESERVED' then
  return 0
end
redis.call('HSET', KEYS[1], 'status', 'SETTLED')
return 1
"""

_LUA_REFUND_GEMINI_BUDGET = _LUA_UTC_DAY_HELPER + """
local prefix = ARGV[1]
local status = redis.call('HGET', KEYS[1], 'status')
if status ~= 'RESERVED' then
  return 0
end
local key_name = redis.call('HGET', KEYS[1], 'key')
local day_bucket = redis.call('HGET', KEYS[1], 'day_bucket')
-- Always mark REFUNDED so duplicate refunds are strictly impossible
redis.call('HSET', KEYS[1], 'status', 'REFUNDED')
if not key_name or not day_bucket then
  return 0
end
local t = redis.call('TIME')
local current_day = utc_day_info(tonumber(t[1]))
if day_bucket ~= current_day then
  return 0
end
local count_key = prefix .. ':budget:count:' .. day_bucket .. ':' .. key_name
local current = tonumber(redis.call('GET', count_key) or '0')
if current > 0 then
  redis.call('DECR', count_key)
end
return 1
"""


def validate_redis_url(redis_url: str) -> str:
    """Validate that REDIS_URL uses redis:// or rediss:// with a hostname.

    Never includes credentials or the full URL in raised error messages.
    """
    cleaned = redis_url.strip()
    if not cleaned:
        raise ValueError("REDIS_URL must not be empty.")
    try:
        parsed = urlparse(cleaned)
    except ValueError as exc:
        raise ValueError("REDIS_URL is not a valid URL.") from exc
    if parsed.scheme.lower() not in {"redis", "rediss"}:
        raise ValueError("REDIS_URL must use the 'redis://' or 'rediss://' scheme.")
    if not parsed.hostname:
        raise ValueError("REDIS_URL must include a hostname.")
    return cleaned


class RedisSecurityStore(SecurityStore):
    """Redis-backed SecurityStore sharing security state across multiple workers.

    Uses atomic Lua scripts for multi-step operations (rate limits, daily quotas,
    concurrency leases, and Gemini budget reservations). Designed for a single
    Redis primary instance (or Sentinel/managed primary) — does not claim Redis
    Cluster hash-slot compatibility for multi-key budget scripts.
    """

    def __init__(
        self,
        client: redis.Redis,
        key_prefix: str = "pr_sentinel",
    ) -> None:
        cleaned_prefix = key_prefix.strip().strip(":")
        if not cleaned_prefix:
            raise ValueError("key_prefix must be non-empty.")
        self._client = client
        self._prefix = cleaned_prefix

        self._consume_oauth_script = self._client.register_script(_LUA_CONSUME_OAUTH_STATE)
        self._rate_limit_script = self._client.register_script(_LUA_CHECK_RATE_LIMIT)
        self._daily_quota_script = self._client.register_script(_LUA_CHECK_DAILY_QUOTA)
        self._acquire_lease_script = self._client.register_script(_LUA_ACQUIRE_LEASE)
        self._renew_lease_script = self._client.register_script(_LUA_RENEW_LEASE)
        self._release_lease_script = self._client.register_script(_LUA_RELEASE_LEASE)
        self._reserve_budget_script = self._client.register_script(_LUA_RESERVE_GEMINI_BUDGET)
        self._settle_budget_script = self._client.register_script(_LUA_SETTLE_GEMINI_BUDGET)
        self._refund_budget_script = self._client.register_script(_LUA_REFUND_GEMINI_BUDGET)

    @classmethod
    def from_url(
        cls,
        redis_url: str,
        *,
        key_prefix: str = "pr_sentinel",
        socket_timeout: float = 2.0,
        socket_connect_timeout: float = 2.0,
        max_connections: int = 20,
    ) -> "RedisSecurityStore":
        """Create a pooled RedisSecurityStore from a redis:// or rediss:// URL."""
        validated_url = validate_redis_url(redis_url)
        if socket_timeout <= 0 or socket_connect_timeout <= 0 or max_connections <= 0:
            raise ValueError("Redis timeout and max_connections values must be positive.")
        client = redis.Redis.from_url(
            validated_url,
            decode_responses=True,
            socket_timeout=socket_timeout,
            socket_connect_timeout=socket_connect_timeout,
            max_connections=max_connections,
            health_check_interval=30,
        )
        return cls(client=client, key_prefix=key_prefix)

    def _k(self, *parts: str) -> str:
        return ":".join((self._prefix, *parts))

    def _redis_now(self) -> float:
        seconds, microseconds = self._client.time()
        return float(seconds) + (float(microseconds) / 1_000_000.0)

    def _utc_day_bucket(self, now: float) -> tuple[str, float, int]:
        dt = datetime.fromtimestamp(now, tz=timezone.utc)
        day_str = dt.strftime("%Y-%m-%d")
        next_midnight = datetime(
            dt.year, dt.month, dt.day, tzinfo=timezone.utc
        ) + timedelta(days=1)
        reset_epoch = next_midnight.timestamp()
        ttl_seconds = max(1, math.ceil(reset_epoch - now))
        return day_str, reset_epoch, ttl_seconds

    def ping(self) -> bool:
        """Verify Redis connectivity without exposing credentials or host details."""
        try:
            return bool(self._client.ping())
        except redis.RedisError as exc:
            raise RuntimeError("Unable to connect to the configured Redis service.") from exc

    def close(self) -> None:
        """Close the Redis client and release pooled connections."""
        try:
            self._client.close()
        except Exception:
            pass
        pool = getattr(self._client, "connection_pool", None)
        if pool is not None:
            try:
                pool.disconnect()
            except Exception:
                pass

    def save_oauth_state(
        self,
        state: str,
        record: OAuthStateRecord,
        ttl_seconds: int,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        payload = json.dumps(
            {
                "code_verifier": record.code_verifier,
                "redirect_to": record.redirect_to,
                "created_at": record.created_at,
                "expires_at": record.expires_at,
            }
        )
        self._client.set(self._k("oauth", state), payload, ex=ttl_seconds)

    def consume_oauth_state(self, state: str) -> Optional[OAuthStateRecord]:
        raw = self._consume_oauth_script(keys=[self._k("oauth", state)])
        if not raw:
            return None
        try:
            data: dict[str, Any] = json.loads(raw)
            record = OAuthStateRecord(
                code_verifier=str(data["code_verifier"]),
                redirect_to=str(data["redirect_to"]),
                created_at=float(data["created_at"]),
                expires_at=float(data["expires_at"]),
            )
        except (ValueError, KeyError, TypeError):
            return None
        if record.expires_at <= self._redis_now():
            return None
        return record

    def create_session(self, record: SessionRecord, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        payload = json.dumps(
            {
                "session_id": record.session_id,
                "user_id": record.user_id,
                "username": record.username,
                "avatar_url": record.avatar_url,
                "csrf_token": record.csrf_token,
                "created_at": record.created_at,
                "expires_at": record.expires_at,
            }
        )
        self._client.set(
            self._k("session", record.session_id),
            payload,
            ex=ttl_seconds,
        )

    def get_session(self, session_id: str) -> Optional[SessionRecord]:
        key = self._k("session", session_id)
        raw = self._client.get(key)
        if not raw:
            return None
        try:
            data: dict[str, Any] = json.loads(raw)
            record = SessionRecord(
                session_id=str(data["session_id"]),
                user_id=str(data["user_id"]),
                username=str(data["username"]),
                avatar_url=data.get("avatar_url"),
                csrf_token=str(data["csrf_token"]),
                created_at=float(data["created_at"]),
                expires_at=float(data["expires_at"]),
            )
        except (ValueError, KeyError, TypeError):
            self._client.delete(key)
            return None
        if record.expires_at <= self._redis_now():
            self._client.delete(key)
            return None
        return record

    def delete_session(self, session_id: str) -> None:
        self._client.delete(self._k("session", session_id))

    def check_rate_limit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        if limit <= 0 or window_seconds <= 0:
            raise ValueError("limit and window_seconds must be positive")
        allowed_int, count, retry_after = self._rate_limit_script(
            keys=[self._k("rl", key)],
            args=[limit, window_seconds],
        )
        return RateLimitResult(
            allowed=bool(int(allowed_int)),
            count=int(count),
            limit=limit,
            retry_after_seconds=int(retry_after),
        )

    def check_and_increment_daily_quota(
        self,
        key: str,
        limit: int,
        amount: int = 1,
    ) -> RateLimitResult:
        if limit <= 0 or amount <= 0:
            raise ValueError("limit and amount must be positive")
        allowed_int, count, retry_after = self._daily_quota_script(
            keys=[],
            args=[self._prefix, key, limit, amount],
        )
        return RateLimitResult(
            allowed=bool(int(allowed_int)),
            count=int(count),
            limit=limit,
            retry_after_seconds=int(retry_after),
        )

    def acquire_concurrency_lease(
        self,
        key: str,
        limit: int,
        ttl_seconds: int,
    ) -> LeaseResult:
        if limit <= 0 or ttl_seconds <= 0:
            raise ValueError("limit and ttl_seconds must be positive")
        lease_id = secrets.token_urlsafe(16)
        acquired_int, active_count = self._acquire_lease_script(
            keys=[self._k("lease", key)],
            args=[limit, ttl_seconds, lease_id],
        )
        acquired = bool(int(acquired_int))
        return LeaseResult(
            acquired=acquired,
            lease_id=lease_id if acquired else None,
            active_count=int(active_count),
            limit=limit,
        )

    def renew_concurrency_lease(
        self,
        key: str,
        lease_id: str,
        ttl_seconds: int,
    ) -> bool:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        renewed_int = self._renew_lease_script(
            keys=[self._k("lease", key)],
            args=[ttl_seconds, lease_id],
        )
        return bool(int(renewed_int))

    def release_concurrency_lease(self, key: str, lease_id: str) -> None:
        self._release_lease_script(
            keys=[self._k("lease", key)],
            args=[lease_id],
        )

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
        allowed_int, used, retry_after, day_str, reset_epoch_raw = (
            self._reserve_budget_script(
                keys=[self._k("budget", "res", rid)],
                args=[self._prefix, key, limit, rid],
            )
        )
        allowed = bool(int(allowed_int))
        day_bucket = str(day_str)
        reset_epoch = float(reset_epoch_raw)
        record = (
            BudgetReservationRecord(
                reservation_id=rid,
                key=key,
                day_bucket=day_bucket,
                status="RESERVED",
                expires_at=reset_epoch,
            )
            if allowed
            else None
        )
        return BudgetReservationResult(
            allowed=allowed,
            reservation=record,
            used=int(used),
            limit=limit,
            retry_after_seconds=int(retry_after),
            day_bucket=day_bucket,
        )

    def settle_gemini_budget(self, reservation_id: str) -> bool:
        return bool(
            int(
                self._settle_budget_script(
                    keys=[self._k("budget", "res", reservation_id)]
                )
            )
        )

    def refund_gemini_budget(self, reservation_id: str) -> bool:
        return bool(
            int(
                self._refund_budget_script(
                    keys=[self._k("budget", "res", reservation_id)],
                    args=[self._prefix],
                )
            )
        )

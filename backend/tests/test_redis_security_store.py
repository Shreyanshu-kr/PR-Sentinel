import os
import threading
import time
import unittest
import uuid
from dataclasses import replace
from unittest.mock import MagicMock, patch

import redis
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app
from app.security.factory import resolve_security_store
from app.security.in_memory_store import InMemorySecurityStore
from app.security.redis_store import RedisSecurityStore, validate_redis_url
from app.security.store import OAuthStateRecord, SecurityStore, SessionRecord
from app.services.gemini_provider import GeminiReviewProvider

_EXPLICIT_TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")
TEST_REDIS_URL = _EXPLICIT_TEST_REDIS_URL or "redis://127.0.0.1:6379/15"


def _real_redis_available(url: str = TEST_REDIS_URL) -> bool:
    try:
        client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_timeout=0.5,
            socket_connect_timeout=0.5,
        )
        try:
            return bool(client.ping())
        finally:
            client.close()
    except Exception:
        return False


def _should_skip_redis_integration(
    explicit_url: str | None = _EXPLICIT_TEST_REDIS_URL,
    available_fn=_real_redis_available,
) -> bool:
    """Only skip real-Redis tests when TEST_REDIS_URL is NOT explicitly configured.

    When TEST_REDIS_URL is explicitly set (e.g., in CI), connectivity failures
    must fail the test suite rather than silently skipping.
    """
    if explicit_url is not None and explicit_url.strip():
        return False
    return not available_fn()


class TestRedisConfigFactoryAndReadiness(unittest.TestCase):
    def test_validate_redis_url_accepts_redis_and_rediss_and_hides_secrets(self) -> None:
        self.assertEqual(
            validate_redis_url("redis://127.0.0.1:6379/0"),
            "redis://127.0.0.1:6379/0",
        )
        self.assertEqual(
            validate_redis_url("rediss://user:supersecret@redis.example.com:6380/1"),
            "rediss://user:supersecret@redis.example.com:6380/1",
        )

        for bad in (
            "",
            "   ",
            "http://127.0.0.1:6379/0",
            "redis://",
            "redis://user:supersecret@/0",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    validate_redis_url(bad)
                self.assertNotIn("supersecret", str(ctx.exception))

    def test_factory_resolution_rules_and_no_silent_fallback(self) -> None:
        dev_no_redis = replace(settings, environment="development", redis_url=None)
        store, owns = resolve_security_store(dev_no_redis)
        self.assertIsInstance(store, InMemorySecurityStore)
        self.assertFalse(owns)

        dev_redis = replace(
            settings,
            environment="development",
            redis_url="redis://127.0.0.1:6379/0",
        )
        store_r, owns_r = resolve_security_store(dev_redis)
        try:
            self.assertIsInstance(store_r, RedisSecurityStore)
            self.assertTrue(owns_r)
        finally:
            store_r.close()

        # Invalid REDIS_URL fails immediately instead of falling back to memory
        dev_bad = replace(
            settings,
            environment="development",
            redis_url="http://not-redis.example.com",
        )
        with self.assertRaises(ValueError):
            resolve_security_store(dev_bad)

        # Production without REDIS_URL and opt-in false fails safely
        prod_no_redis = replace(
            settings,
            environment="production",
            redis_url=None,
            allow_in_memory_store_in_production=False,
        )
        with self.assertRaises(RuntimeError):
            resolve_security_store(prod_no_redis)

        # Production with REDIS_URL resolves RedisSecurityStore
        prod_redis = replace(
            settings,
            environment="production",
            redis_url="rediss://redis.example.com:6380/0",
            allow_in_memory_store_in_production=False,
        )
        prod_store, prod_owns = resolve_security_store(prod_redis)
        try:
            self.assertIsInstance(prod_store, RedisSecurityStore)
            self.assertTrue(prod_owns)
        finally:
            prod_store.close()

    def test_lifespan_pings_on_startup_and_closes_on_shutdown(self) -> None:
        fake_store = MagicMock(spec=RedisSecurityStore)
        fake_store.ping.return_value = True
        redis_settings = replace(
            settings,
            environment="production",
            cors_origins=["https://app.example.com"],
            frontend_app_url="https://app.example.com",
            github_oauth_redirect_uri="https://api.example.com/api/auth/callback",
            github_oauth_client_id="gh-prod-client-id",
            github_oauth_client_secret="gh-prod-client-secret-value",
            session_cookie_secure=True,
            redis_url="redis://127.0.0.1:6379/0",
        )
        with patch("app.main.settings", redis_settings), patch(
            "app.main.resolve_security_store",
            return_value=(fake_store, True),
        ):
            app = create_app()
            with TestClient(app) as client:
                resp = client.get("/api/ready")
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json(), {"status": "ready", "store": "redis"})
        fake_store.ping.assert_called()
        fake_store.close.assert_called_once()

    def test_readiness_returns_503_without_secrets_when_redis_down(self) -> None:
        fake_store = MagicMock(spec=RedisSecurityStore)
        fake_store.ping.side_effect = RuntimeError(
            "Unable to connect to the configured Redis service."
        )
        app = create_app(security_store=fake_store)
        resp = TestClient(app).get("/api/ready")
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json(), {"status": "unavailable", "store": "redis"})

    def test_readiness_reports_in_memory_when_using_in_memory_store(self) -> None:
        app = create_app(security_store=InMemorySecurityStore())
        resp = TestClient(app).get("/api/ready")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ready", "store": "in_memory"})

    def test_redis_store_implements_full_contract_and_validates_inputs(self) -> None:
        self.assertTrue(issubclass(RedisSecurityStore, SecurityStore))
        fake_client = MagicMock(spec=redis.Redis)
        store = RedisSecurityStore(fake_client, key_prefix="test_prefix")

        with self.assertRaises(ValueError):
            RedisSecurityStore(fake_client, key_prefix="   ")
        with self.assertRaises(ValueError):
            store.save_oauth_state(
                "s",
                OAuthStateRecord("v", "http://localhost", 1.0, 2.0),
                ttl_seconds=0,
            )
        with self.assertRaises(ValueError):
            store.check_rate_limit("k", limit=0, window_seconds=60)
        with self.assertRaises(ValueError):
            store.check_and_increment_daily_quota("k", limit=1, amount=0)
        with self.assertRaises(ValueError):
            store.acquire_concurrency_lease("k", limit=1, ttl_seconds=0)
        with self.assertRaises(ValueError):
            store.renew_concurrency_lease("k", "lid", ttl_seconds=0)
        with self.assertRaises(ValueError):
            store.reserve_gemini_budget("k", limit=0)
        with self.assertRaises(ValueError):
            store.reserve_gemini_budget("k", limit=1, reservation_id="   ")

    def test_redis_failure_does_not_allow_unreserved_gemini_dispatch(self) -> None:
        import httpx

        failing_store = MagicMock(spec=RedisSecurityStore)
        failing_store.reserve_gemini_budget.side_effect = redis.ConnectionError(
            "connection refused"
        )
        http_calls = 0

        def handler(_req: httpx.Request) -> httpx.Response:
            nonlocal http_calls
            http_calls += 1
            return httpx.Response(200, json={})

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            provider = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=failing_store,
                daily_budget_limit=5,
            )
            with self.assertRaises(redis.ConnectionError):
                provider.generate_review("sys", "prompt")
            self.assertEqual(http_calls, 0)

    def test_daily_quota_and_budget_use_atomic_lua_without_python_time_or_hget(self) -> None:
        fake_client = MagicMock(spec=redis.Redis)
        store = RedisSecurityStore(fake_client, key_prefix="atomic_test")

        # Quota call invokes Lua directly without separate client.time() round-trip
        store._daily_quota_script = MagicMock(return_value=[1, 1, 0])
        res_q = store.check_and_increment_daily_quota("quota:file:1", limit=5, amount=1)
        self.assertTrue(res_q.allowed)
        self.assertEqual(res_q.count, 1)
        fake_client.time.assert_not_called()
        store._daily_quota_script.assert_called_once_with(
            keys=[],
            args=["atomic_test", "quota:file:1", 5, 1],
        )

        # Reserve call invokes Lua directly without separate client.time() round-trip
        store._reserve_budget_script = MagicMock(
            return_value=[1, 1, 0, "2026-12-24", "1798156800"]
        )
        res_b = store.reserve_gemini_budget("gemini:global", limit=10, reservation_id="r-1")
        self.assertTrue(res_b.allowed)
        self.assertEqual(res_b.day_bucket, "2026-12-24")
        fake_client.time.assert_not_called()
        store._reserve_budget_script.assert_called_once_with(
            keys=["atomic_test:budget:res:r-1"],
            args=["atomic_test", "gemini:global", 10, "r-1"],
        )

        # Refund call invokes Lua directly with zero Python HGET or TIME pre-reads
        store._refund_budget_script = MagicMock(return_value=1)
        self.assertTrue(store.refund_gemini_budget("r-1"))
        fake_client.hget.assert_not_called()
        fake_client.time.assert_not_called()
        store._refund_budget_script.assert_called_once_with(
            keys=["atomic_test:budget:res:r-1"],
            args=["atomic_test"],
        )

    def test_utc_civil_date_math_matches_python_utc(self) -> None:
        from datetime import datetime, timezone

        def py_civil_from_epoch(unix_sec: int) -> tuple[str, int, int]:
            days = unix_sec // 86400
            sec_of_day = unix_sec - (days * 86400)
            ttl = max(1, 86400 - sec_of_day)
            reset_epoch = (days + 1) * 86400

            z = days + 719468
            era = z // 146097
            doe = z - era * 146097
            yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
            y = yoe + era * 400
            doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
            mp = (5 * doy + 2) // 153
            d = doy - (153 * mp + 2) // 5 + 1
            m = mp + 3 if mp < 10 else mp - 9
            if m <= 2:
                y += 1
            return f"{y:04d}-{m:02d}-{d:02d}", reset_epoch, ttl

        sample_timestamps = [
            0,  # 1970-01-01 00:00:00Z
            int(datetime(2024, 2, 29, 23, 59, 59, tzinfo=timezone.utc).timestamp()),
            int(datetime(2024, 3, 1, 0, 0, 0, tzinfo=timezone.utc).timestamp()),
            int(datetime(2026, 12, 24, 23, 59, 59, tzinfo=timezone.utc).timestamp()),
            int(datetime(2026, 12, 25, 0, 0, 0, tzinfo=timezone.utc).timestamp()),
            int(datetime(2100, 3, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp()),
        ]
        for ts in sample_timestamps:
            with self.subTest(ts=ts):
                day_str, reset_epoch, ttl = py_civil_from_epoch(ts)
                expected = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
                self.assertEqual(day_str, expected)
                self.assertEqual(reset_epoch - ts, ttl)
                self.assertGreaterEqual(ttl, 1)
                self.assertLessEqual(ttl, 86400)

    def test_skip_policy_fails_loudly_when_test_redis_url_explicit(self) -> None:
        # Unset + unavailable -> skip locally
        self.assertTrue(
            _should_skip_redis_integration(explicit_url=None, available_fn=lambda: False)
        )
        # Unset + available -> run locally
        self.assertFalse(
            _should_skip_redis_integration(explicit_url=None, available_fn=lambda: True)
        )
        # Explicitly set + unavailable -> MUST NOT skip (fail CI loudly)
        self.assertFalse(
            _should_skip_redis_integration(
                explicit_url="redis://127.0.0.1:6399/15",
                available_fn=lambda: False,
            )
        )
        # Explicitly set + available -> run
        self.assertFalse(
            _should_skip_redis_integration(
                explicit_url="redis://127.0.0.1:6379/15",
                available_fn=lambda: True,
            )
        )


@unittest.skipIf(
    _should_skip_redis_integration(),
    f"TEST_REDIS_URL not configured and local Redis unavailable at {TEST_REDIS_URL}",
)
class TestRedisSecurityStoreIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.prefix = f"pr_sentinel_test_{uuid.uuid4().hex[:12]}"
        self.store_a = RedisSecurityStore.from_url(TEST_REDIS_URL, key_prefix=self.prefix)
        self.store_b = RedisSecurityStore.from_url(TEST_REDIS_URL, key_prefix=self.prefix)
        self.store_a.ping()

    def tearDown(self) -> None:
        try:
            raw_client = self.store_a._client
            keys = list(raw_client.scan_iter(match=f"{self.prefix}:*"))
            if keys:
                raw_client.delete(*keys)
        finally:
            self.store_a.close()
            self.store_b.close()

    def test_oauth_state_cross_worker_single_use_and_expiry(self) -> None:
        now = time.time()
        record = OAuthStateRecord(
            code_verifier="verifier-123",
            redirect_to="http://localhost:5173",
            created_at=now,
            expires_at=now + 60,
        )
        self.store_a.save_oauth_state("state-xyz", record, ttl_seconds=60)
        consumed = self.store_b.consume_oauth_state("state-xyz")
        self.assertIsNotNone(consumed)
        assert consumed is not None
        self.assertEqual(consumed.code_verifier, "verifier-123")
        # Replay fails on both workers
        self.assertIsNone(self.store_a.consume_oauth_state("state-xyz"))
        self.assertIsNone(self.store_b.consume_oauth_state("state-xyz"))

    def test_session_cross_worker_create_read_and_revoke(self) -> None:
        now = time.time()
        sess = SessionRecord(
            session_id="sess-redis-1",
            user_id="101",
            username="alice",
            avatar_url=None,
            csrf_token="csrf-123",
            created_at=now,
            expires_at=now + 60,
        )
        self.store_a.create_session(sess, ttl_seconds=60)
        loaded = self.store_b.get_session("sess-redis-1")
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded.username, "alice")
        self.assertEqual(loaded.csrf_token, "csrf-123")

        self.store_a.delete_session("sess-redis-1")
        self.assertIsNone(self.store_b.get_session("sess-redis-1"))

    def test_rate_limit_and_quota_shared_atomically_across_workers(self) -> None:
        total = 12
        barrier = threading.Barrier(total)
        rl_allowed = 0
        quota_allowed = 0
        lock = threading.Lock()

        def worker(idx: int) -> None:
            nonlocal rl_allowed, quota_allowed
            store = self.store_a if idx % 2 == 0 else self.store_b
            barrier.wait()
            rl = store.check_rate_limit("rl:shared", limit=5, window_seconds=60)
            qt = store.check_and_increment_daily_quota("quota:shared", limit=4, amount=1)
            with lock:
                if rl.allowed:
                    rl_allowed += 1
                if qt.allowed:
                    quota_allowed += 1

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(total)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(rl_allowed, 5)
        self.assertEqual(quota_allowed, 4)

    def test_concurrency_leases_renew_and_owner_only_release(self) -> None:
        l1 = self.store_a.acquire_concurrency_lease("lease:shared", limit=1, ttl_seconds=30)
        self.assertTrue(l1.acquired and l1.lease_id is not None)
        assert l1.lease_id is not None

        # Second worker blocked
        l2 = self.store_b.acquire_concurrency_lease("lease:shared", limit=1, ttl_seconds=30)
        self.assertFalse(l2.acquired)

        # Wrong lease ID cannot renew or release
        self.assertFalse(self.store_b.renew_concurrency_lease("lease:shared", "wrong-id", 30))
        self.store_b.release_concurrency_lease("lease:shared", "wrong-id")
        self.assertFalse(
            self.store_b.acquire_concurrency_lease("lease:shared", limit=1, ttl_seconds=30).acquired
        )

        # Owner can renew and release from other worker
        self.assertTrue(self.store_b.renew_concurrency_lease("lease:shared", l1.lease_id, 60))
        self.store_b.release_concurrency_lease("lease:shared", l1.lease_id)
        self.assertTrue(
            self.store_a.acquire_concurrency_lease("lease:shared", limit=1, ttl_seconds=30).acquired
        )

    def test_gemini_budget_reservations_cross_worker_and_idempotency(self) -> None:
        total = 12
        cap = 4
        barrier = threading.Barrier(total)
        allowed = 0
        lock = threading.Lock()

        def worker(idx: int) -> None:
            nonlocal allowed
            store = self.store_a if idx % 2 == 0 else self.store_b
            barrier.wait()
            res = store.reserve_gemini_budget("gemini:global", limit=cap)
            with lock:
                if res.allowed:
                    allowed += 1

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(total)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(allowed, cap)

        # Separate key for duplicate / settle / refund checks
        r1 = self.store_a.reserve_gemini_budget("gemini:idemp", limit=2, reservation_id="rid-1")
        self.assertTrue(r1.allowed)
        dup = self.store_b.reserve_gemini_budget("gemini:idemp", limit=2, reservation_id="rid-1")
        self.assertFalse(dup.allowed)
        self.assertEqual(dup.used, 1)

        # Refund once from other worker; duplicate refund is False
        self.assertTrue(self.store_b.refund_gemini_budget("rid-1"))
        self.assertFalse(self.store_a.refund_gemini_budget("rid-1"))

        # Settle prevents refund
        r2 = self.store_a.reserve_gemini_budget("gemini:idemp", limit=2, reservation_id="rid-2")
        self.assertTrue(r2.allowed)
        self.assertTrue(self.store_b.settle_gemini_budget("rid-2"))
        self.assertFalse(self.store_a.settle_gemini_budget("rid-2"))
        self.assertFalse(self.store_a.refund_gemini_budget("rid-2"))


if __name__ == "__main__":
    unittest.main()

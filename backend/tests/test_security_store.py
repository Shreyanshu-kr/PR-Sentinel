import threading
import unittest

from app.core.config import _parse_positive_int, settings
from app.security.in_memory_store import InMemorySecurityStore, hold_concurrency_lease
from app.security.store import OAuthStateRecord, SessionRecord


class _FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestSecurityConfigDefaults(unittest.TestCase):
    def test_approved_default_limits(self) -> None:
        self.assertEqual(settings.rate_limit_file_reviews_per_minute, 10)
        self.assertEqual(settings.rate_limit_repo_reviews_per_minute, 2)
        self.assertEqual(settings.rate_limit_auth_per_minute, 10)
        self.assertEqual(settings.rate_limit_github_per_minute, 30)
        self.assertEqual(settings.daily_quota_file_reviews, 25)
        self.assertEqual(settings.daily_quota_repo_reviews, 3)
        self.assertEqual(settings.daily_gemini_call_budget, 200)
        self.assertEqual(settings.max_concurrent_reviews_per_user, 2)
        self.assertEqual(settings.max_concurrent_reviews_global, 6)
        self.assertEqual(settings.session_ttl_seconds, 86400)

    def test_parse_positive_int_handles_invalid_zero_and_negative(self) -> None:
        self.assertEqual(_parse_positive_int("42", 10), 42)
        self.assertEqual(_parse_positive_int("0", 10), 10)
        self.assertEqual(_parse_positive_int("-5", 10), 10)
        self.assertEqual(_parse_positive_int("not-a-number", 10), 10)
        self.assertEqual(_parse_positive_int("", 10), 10)

    def test_environment_whitespace_normalizes_production_cookie_secure(self) -> None:
        import os
        from unittest.mock import patch
        from app.core.config import Settings

        with patch.dict(os.environ, {"ENVIRONMENT": "  PRODUCTION  "}, clear=False):
            os.environ.pop("SESSION_COOKIE_SECURE", None)
            cfg = Settings()
        self.assertEqual(cfg.environment, "production")
        self.assertTrue(cfg.session_cookie_secure)


class TestInMemorySecurityStore(unittest.TestCase):
    def test_oauth_state_single_use_and_expiry(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)

        rec = OAuthStateRecord(
            code_verifier="verifier-abc",
            redirect_to="/",
            created_at=clock(),
            expires_at=clock() + 300,
        )
        store.save_oauth_state("state-1", rec, ttl_seconds=300)

        consumed = store.consume_oauth_state("state-1")
        self.assertIsNotNone(consumed)
        self.assertEqual(consumed.code_verifier, "verifier-abc")
        # Second consumption must return None (single-use)
        self.assertIsNone(store.consume_oauth_state("state-1"))

        expired_rec = OAuthStateRecord(
            code_verifier="verifier-old",
            redirect_to="/",
            created_at=clock(),
            expires_at=clock() + 60,
        )
        store.save_oauth_state("state-expired", expired_rec, ttl_seconds=60)
        clock.advance(61)
        self.assertIsNone(store.consume_oauth_state("state-expired"))

    def test_session_lifecycle_and_expiry(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)

        session = SessionRecord(
            session_id="sess-1",
            user_id="123",
            username="octocat",
            avatar_url="https://avatars.githubusercontent.com/u/123",
            csrf_token="csrf-xyz",
            created_at=clock(),
            expires_at=clock() + 3600,
        )
        store.create_session(session, ttl_seconds=3600)
        self.assertEqual(store.get_session("sess-1"), session)

        clock.advance(3601)
        self.assertIsNone(store.get_session("sess-1"))

        # Explicit delete (logout)
        active = SessionRecord(
            session_id="sess-2",
            user_id="123",
            username="octocat",
            avatar_url=None,
            csrf_token="csrf-2",
            created_at=clock(),
            expires_at=clock() + 3600,
        )
        store.create_session(active, ttl_seconds=3600)
        store.delete_session("sess-2")
        self.assertIsNone(store.get_session("sess-2"))

    def test_rate_limit_window_reset_and_isolation(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)

        r1 = store.check_rate_limit("user:1:file", limit=2, window_seconds=60)
        r2 = store.check_rate_limit("user:1:file", limit=2, window_seconds=60)
        r3 = store.check_rate_limit("user:1:file", limit=2, window_seconds=60)
        other_user = store.check_rate_limit("user:2:file", limit=2, window_seconds=60)
        other_ip = store.check_rate_limit("ip:203.0.113.10:github", limit=2, window_seconds=60)

        self.assertTrue(r1.allowed)
        self.assertTrue(r2.allowed)
        self.assertFalse(r3.allowed)
        self.assertGreater(r3.retry_after_seconds, 0)
        self.assertTrue(other_user.allowed)
        self.assertTrue(other_ip.allowed)

        clock.advance(60)
        r4 = store.check_rate_limit("user:1:file", limit=2, window_seconds=60)
        self.assertTrue(r4.allowed)
        self.assertEqual(r4.count, 1)

    def test_rate_limit_atomic_under_concurrency(self) -> None:
        store = InMemorySecurityStore()
        results: list[bool] = []
        lock = threading.Lock()
        barrier = threading.Barrier(20)

        def worker() -> None:
            barrier.wait()
            res = store.check_rate_limit("shared-key", limit=10, window_seconds=60)
            with lock:
                results.append(res.allowed)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(results.count(True), 10)
        self.assertEqual(results.count(False), 10)

    def test_daily_quota_enforcement_and_utc_reset(self) -> None:
        # 2026-12-23 23:59:50 UTC
        clock = _FakeClock(start=1798070390.0)
        store = InMemorySecurityStore(clock=clock)

        q1 = store.check_and_increment_daily_quota("gemini:global", limit=5, amount=3)
        q2 = store.check_and_increment_daily_quota("gemini:global", limit=5, amount=3)
        other_bucket = store.check_and_increment_daily_quota("user:1:repo", limit=3, amount=1)

        self.assertTrue(q1.allowed)
        self.assertEqual(q1.count, 3)
        self.assertFalse(q2.allowed)
        self.assertEqual(q2.count, 3)
        self.assertGreater(q2.retry_after_seconds, 0)
        self.assertTrue(other_bucket.allowed)

        # Advance past UTC midnight -> quota resets
        clock.advance(20)
        q3 = store.check_and_increment_daily_quota("gemini:global", limit=5, amount=2)
        self.assertTrue(q3.allowed)
        self.assertEqual(q3.count, 2)

    def test_concurrency_lease_expiry_and_exception_cleanup(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)

        l1 = store.acquire_concurrency_lease("review:user:1", limit=2, ttl_seconds=30)
        l2 = store.acquire_concurrency_lease("review:user:1", limit=2, ttl_seconds=30)
        l3 = store.acquire_concurrency_lease("review:user:1", limit=2, ttl_seconds=30)

        self.assertTrue(l1.acquired)
        self.assertTrue(l2.acquired)
        self.assertFalse(l3.acquired)
        self.assertEqual(l3.active_count, 2)

        # Release and verify idempotent double release
        assert l1.lease_id is not None
        store.release_concurrency_lease("review:user:1", l1.lease_id)
        store.release_concurrency_lease("review:user:1", l1.lease_id)

        # Context manager must release even if body raises
        with self.assertRaises(RuntimeError):
            with hold_concurrency_lease(
                store, "review:user:1", limit=2, ttl_seconds=30
            ) as held:
                self.assertTrue(held.acquired)
                raise RuntimeError("boom")

        # Expired lease l2 must never permanently block future requests
        clock.advance(31)
        l4 = store.acquire_concurrency_lease("review:user:1", limit=1, ttl_seconds=30)
        self.assertTrue(l4.acquired)
        self.assertEqual(l4.active_count, 1)

    def test_daily_quota_atomic_under_twenty_threads(self) -> None:
        store = InMemorySecurityStore()
        results: list[bool] = []
        lock = threading.Lock()
        barrier = threading.Barrier(20)

        def worker() -> None:
            barrier.wait()
            res = store.check_and_increment_daily_quota("quota:shared", limit=5, amount=1)
            with lock:
                results.append(res.allowed)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(results.count(True), 5)
        self.assertEqual(results.count(False), 15)

    def test_concurrency_lease_atomic_under_twenty_threads(self) -> None:
        store = InMemorySecurityStore()
        acquired: list[bool] = []
        lock = threading.Lock()
        barrier = threading.Barrier(20)

        def worker() -> None:
            barrier.wait()
            lease = store.acquire_concurrency_lease("review:global", limit=2, ttl_seconds=60)
            with lock:
                acquired.append(lease.acquired)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(acquired.count(True), 2)
        self.assertEqual(acquired.count(False), 18)

    def test_oauth_state_concurrent_consume_allows_exactly_one(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)
        store.save_oauth_state(
            "race-state",
            OAuthStateRecord(
                code_verifier="v",
                redirect_to="/",
                created_at=clock(),
                expires_at=clock() + 300,
            ),
            ttl_seconds=300,
        )

        outcomes: list[bool] = []
        lock = threading.Lock()
        barrier = threading.Barrier(10)

        def worker() -> None:
            barrier.wait()
            rec = store.consume_oauth_state("race-state")
            with lock:
                outcomes.append(rec is not None)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(outcomes.count(True), 1)
        self.assertEqual(outcomes.count(False), 9)

    def test_wrong_lease_id_cannot_release_or_renew_active_lease(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)
        lease = store.acquire_concurrency_lease("review:user:9", limit=1, ttl_seconds=60)
        self.assertTrue(lease.acquired)

        # Wrong lease_id cannot release or renew
        store.release_concurrency_lease("review:user:9", "wrong-lease-id")
        self.assertFalse(store.renew_concurrency_lease("review:user:9", "wrong-lease-id", 60))

        # Unsuccessful acquisition must not disturb existing lease
        denied = store.acquire_concurrency_lease("review:user:9", limit=1, ttl_seconds=60)
        self.assertFalse(denied.acquired)
        self.assertEqual(denied.active_count, 1)

        with hold_concurrency_lease(store, "review:user:9", limit=1, ttl_seconds=60) as held:
            self.assertFalse(held.acquired)

        # Original lease is still active
        still_denied = store.acquire_concurrency_lease("review:user:9", limit=1, ttl_seconds=60)
        self.assertFalse(still_denied.acquired)

    def test_lease_renewal_extends_active_and_rejects_expired(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)
        lease = store.acquire_concurrency_lease("review:user:7", limit=1, ttl_seconds=30)
        assert lease.lease_id is not None

        clock.advance(20)
        self.assertTrue(store.renew_concurrency_lease("review:user:7", lease.lease_id, 60))

        # Past original 30s deadline, lease must still be held (now expires at 20+60=80)
        clock.advance(40)
        self.assertFalse(store.acquire_concurrency_lease("review:user:7", limit=1, ttl_seconds=30).acquired)

        # Past renewed deadline -> renewal rejected and new acquisition succeeds
        clock.advance(25)
        self.assertFalse(store.renew_concurrency_lease("review:user:7", lease.lease_id, 60))
        self.assertTrue(store.acquire_concurrency_lease("review:user:7", limit=1, ttl_seconds=30).acquired)

    def test_invalid_limits_ttls_and_amounts_raise_value_error(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)
        rec = OAuthStateRecord("v", "/", clock(), clock() + 60)
        sess = SessionRecord("s", "1", "u", None, "c", clock(), clock() + 60)

        with self.assertRaises(ValueError):
            store.save_oauth_state("st", rec, ttl_seconds=0)
        with self.assertRaises(ValueError):
            store.create_session(sess, ttl_seconds=-1)
        with self.assertRaises(ValueError):
            store.check_rate_limit("k", limit=0, window_seconds=60)
        with self.assertRaises(ValueError):
            store.check_rate_limit("k", limit=1, window_seconds=0)
        with self.assertRaises(ValueError):
            store.check_and_increment_daily_quota("k", limit=0, amount=1)
        with self.assertRaises(ValueError):
            store.check_and_increment_daily_quota("k", limit=1, amount=0)
        with self.assertRaises(ValueError):
            store.acquire_concurrency_lease("k", limit=0, ttl_seconds=10)
        with self.assertRaises(ValueError):
            store.acquire_concurrency_lease("k", limit=1, ttl_seconds=-5)
        with self.assertRaises(ValueError):
            store.renew_concurrency_lease("k", "lid", ttl_seconds=0)

    def test_opportunistic_cleanup_removes_only_expired_entries(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock, prune_threshold=2)

        # OAuth states: one expires, one remains active
        store.save_oauth_state("old", OAuthStateRecord("v1", "/", clock(), clock() + 10), ttl_seconds=10)
        store.save_oauth_state("active", OAuthStateRecord("v2", "/", clock(), clock() + 100), ttl_seconds=100)
        clock.advance(20)
        store.save_oauth_state("new", OAuthStateRecord("v3", "/", clock(), clock() + 100), ttl_seconds=100)
        self.assertNotIn("old", store._oauth_states)
        self.assertIsNotNone(store.consume_oauth_state("active"))

        # Sessions: one expires, one remains active
        store.create_session(SessionRecord("s-old", "1", "a", None, "c1", clock(), clock() + 10), ttl_seconds=10)
        store.create_session(SessionRecord("s-active", "2", "b", None, "c2", clock(), clock() + 100), ttl_seconds=100)
        clock.advance(20)
        store.create_session(SessionRecord("s-new", "3", "c", None, "c3", clock(), clock() + 100), ttl_seconds=100)
        self.assertNotIn("s-old", store._sessions)
        self.assertIsNotNone(store.get_session("s-active"))

        # Rate limits: one expires, one remains active
        store.check_rate_limit("ip:old", limit=5, window_seconds=10)
        store.check_rate_limit("ip:active", limit=5, window_seconds=100)
        clock.advance(20)
        store.check_rate_limit("ip:new", limit=5, window_seconds=100)
        self.assertNotIn("ip:old", store._rate_limits)
        self.assertIn("ip:active", store._rate_limits)


if __name__ == "__main__":
    unittest.main()

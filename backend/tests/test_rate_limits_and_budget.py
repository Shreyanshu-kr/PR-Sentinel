import threading
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app
from app.schemas.github import (
    FileContentResponse,
    RepositoryInfo,
    RepositoryTreeResponse,
    TreeItem,
)
from app.schemas.repository_review import RepositoryReviewRequest
from app.schemas.review import StaticAnalysisSummary
from app.security.in_memory_store import InMemorySecurityStore
from app.security.rate_limiter import (
    ERROR_CONCURRENCY_LIMIT,
    ERROR_DAILY_QUOTA,
    ERROR_GEMINI_BUDGET,
    ERROR_RATE_LIMIT,
    GEMINI_DAILY_BUDGET_KEY,
    GLOBAL_REVIEW_LEASE_KEY,
    LeaseGuard,
    ManagedLeaseHeartbeat,
)
from app.security.store import SessionRecord
from app.services.ai_provider import (
    AIProviderResponseError,
    AIProviderTimeoutError,
    GeminiBudgetExceeded,
    ReviewLeaseLostError,
)
from app.services.gemini_provider import GeminiReviewProvider
from app.services.repository_review_service import review_repository

ALLOWED_ORIGIN = "http://localhost:5173"


class _FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self._lock = threading.Lock()
        self.now = start

    def __call__(self) -> float:
        with self._lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


def _sample_file_review_payload() -> dict:
    return {
        "summary": "Clean file.",
        "overall_status": "passed",
        "findings": [],
        "static_analysis": {"status": "skipped", "tools": []},
    }


def _sample_repo() -> RepositoryInfo:
    return RepositoryInfo(
        name="demo",
        owner="acme",
        full_name="acme/demo",
        description="Demo repo",
        stars=1,
        forks=0,
        language="Python",
        default_branch="main",
        html_url="https://github.com/acme/demo",
        updated_at="2026-12-20T00:00:00Z",
        visibility="public",
        is_private=False,
    )


def _sample_repo_review_payload() -> dict:
    return {
        "repository": _sample_repo().model_dump(),
        "branch": "main",
        "overall_status": "passed",
        "summary": "No issues found.",
        "total_discovered_files": 0,
        "total_analyzed_files": 0,
        "total_findings": 0,
        "severity_counts": {},
        "category_counts": {},
        "findings": [],
        "findings_by_file": [],
        "skipped_files": [],
        "warnings": [],
        "static_analysis": {"status": "skipped", "tools": []},
    }


def _gemini_ok_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": '{"summary":"ok","overall_status":"passed","findings":[]}'
                            }
                        ]
                    }
                }
            ]
        },
    )


class TestGeminiBudgetReservations(unittest.TestCase):
    def test_concurrent_reservations_never_exceed_cap(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)
        cap = 5
        threads_count = 20
        barrier = threading.Barrier(threads_count)
        allowed_ids: list[str] = []
        rejected = 0
        lock = threading.Lock()

        def worker() -> None:
            nonlocal rejected
            barrier.wait()
            res = store.reserve_gemini_budget(GEMINI_DAILY_BUDGET_KEY, limit=cap)
            with lock:
                if res.allowed and res.reservation is not None:
                    allowed_ids.append(res.reservation.reservation_id)
                else:
                    rejected += 1

        threads = [threading.Thread(target=worker) for _ in range(threads_count)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(allowed_ids), cap)
        self.assertEqual(len(set(allowed_ids)), cap)
        self.assertEqual(rejected, threads_count - cap)

    def test_duplicate_reservation_id_rejected_without_double_counting(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)
        first = store.reserve_gemini_budget(
            GEMINI_DAILY_BUDGET_KEY, limit=5, reservation_id="dup-res-1"
        )
        second = store.reserve_gemini_budget(
            GEMINI_DAILY_BUDGET_KEY, limit=5, reservation_id="dup-res-1"
        )
        self.assertTrue(first.allowed)
        self.assertFalse(second.allowed)
        self.assertIsNone(second.reservation)
        self.assertEqual(second.used, 1)

    def test_refund_once_and_never_after_settlement_or_next_day(self) -> None:
        # Start near end of a UTC day
        start = datetime(2026, 12, 24, 23, 59, 0, tzinfo=timezone.utc).timestamp()
        clock = _FakeClock(start=start)
        store = InMemorySecurityStore(clock=clock)

        r1 = store.reserve_gemini_budget(GEMINI_DAILY_BUDGET_KEY, limit=1)
        assert r1.reservation is not None
        self.assertTrue(r1.allowed)

        # Cap reached
        self.assertFalse(store.reserve_gemini_budget(GEMINI_DAILY_BUDGET_KEY, limit=1).allowed)

        # Refund once frees budget; second refund does nothing
        self.assertTrue(store.refund_gemini_budget(r1.reservation.reservation_id))
        self.assertFalse(store.refund_gemini_budget(r1.reservation.reservation_id))

        # Reserve and settle -> cannot refund after settlement
        r2 = store.reserve_gemini_budget(GEMINI_DAILY_BUDGET_KEY, limit=1)
        assert r2.reservation is not None
        self.assertTrue(store.settle_gemini_budget(r2.reservation.reservation_id))
        self.assertFalse(store.settle_gemini_budget(r2.reservation.reservation_id))
        self.assertFalse(store.refund_gemini_budget(r2.reservation.reservation_id))

        # Advance past UTC midnight -> fresh budget; prior-day reservation cannot decrement today
        r3_day1 = store.reserve_gemini_budget(GEMINI_DAILY_BUDGET_KEY, limit=2)
        assert r3_day1.reservation is not None
        clock.advance(120)
        r_day2 = store.reserve_gemini_budget(GEMINI_DAILY_BUDGET_KEY, limit=2)
        self.assertEqual(r_day2.used, 1)
        self.assertFalse(store.refund_gemini_budget(r3_day1.reservation.reservation_id))
        # Today's count must still be 1 (next reservation yields used=2)
        r_day2_second = store.reserve_gemini_budget(GEMINI_DAILY_BUDGET_KEY, limit=2)
        self.assertEqual(r_day2_second.used, 2)

    def test_provider_consumes_budget_per_dispatch_and_refunds_pre_dispatch_error(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)
        calls = 0

        def ok_handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return _gemini_ok_response()

        with httpx.Client(transport=httpx.MockTransport(ok_handler)) as client:
            provider = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=store,
                daily_budget_limit=2,
            )
            provider.generate_review("sys", "file1")
            provider.generate_review("sys", "file2")

            # Third call blocked BEFORE HTTP dispatch
            with self.assertRaises(GeminiBudgetExceeded) as ctx:
                provider.generate_review("sys", "file3")
            self.assertGreaterEqual(ctx.exception.retry_after_seconds, 1)
            self.assertEqual(calls, 2)

        # Pre-dispatch failure (build_request fails) consumes zero budget
        fresh_store = InMemorySecurityStore(clock=clock)
        with httpx.Client(transport=httpx.MockTransport(ok_handler)) as client:
            provider = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=fresh_store,
                daily_budget_limit=1,
            )
            with patch.object(client, "build_request", side_effect=RuntimeError("bad payload")):
                with self.assertRaises(RuntimeError):
                    provider.generate_review("sys", "file1")

            # Budget still available because request was never dispatched
            provider.generate_review("sys", "file1")

    def test_provider_keeps_budget_on_timeout_network_error_and_http_errors(self) -> None:
        for mode in ("timeout", "connect", "http_500", "http_429"):
            with self.subTest(mode=mode):
                store = InMemorySecurityStore(clock=_FakeClock())

                def handler(request: httpx.Request, _m=mode) -> httpx.Response:
                    if _m == "timeout":
                        raise httpx.ReadTimeout("timeout", request=request)
                    if _m == "connect":
                        raise httpx.ConnectError("ambiguous", request=request)
                    if _m == "http_500":
                        return httpx.Response(500, text="server error")
                    return httpx.Response(429, text="rate limit")

                with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                    provider = GeminiReviewProvider(
                        api_key="fake-key",
                        model="gemini-2.5-flash",
                        client=client,
                        security_store=store,
                        daily_budget_limit=1,
                    )
                    with self.assertRaises((AIProviderTimeoutError, AIProviderResponseError, Exception)):
                        provider.generate_review("sys", "file1")

                    # Budget unit must remain consumed (no refund after dispatch started)
                    with self.assertRaises(GeminiBudgetExceeded):
                        provider.generate_review("sys", "file2")

    def test_settlement_and_refund_store_errors_never_mask_original_outcome(self) -> None:
        # 1. Settlement failure does not mask successful Gemini response
        store_ok = InMemorySecurityStore(clock=_FakeClock())
        with httpx.Client(transport=httpx.MockTransport(lambda _r: _gemini_ok_response())) as client:
            provider = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=store_ok,
                daily_budget_limit=1,
            )
            with patch.object(
                store_ok,
                "settle_gemini_budget",
                side_effect=RuntimeError("store down"),
            ):
                result = provider.generate_review("sys", "file1")
            self.assertIn("overall_status", result)
            # Reservation remains conservatively counted (cannot reserve another unit)
            with self.assertRaises(GeminiBudgetExceeded):
                provider.generate_review("sys", "file2")

        # 2. Settlement failure does not mask original provider exception
        store_err = InMemorySecurityStore(clock=_FakeClock())

        def timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timeout", request=request)

        with httpx.Client(transport=httpx.MockTransport(timeout_handler)) as client:
            provider = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=store_err,
                daily_budget_limit=1,
            )
            with patch.object(
                store_err,
                "settle_gemini_budget",
                side_effect=RuntimeError("store down"),
            ):
                with self.assertRaises(AIProviderTimeoutError):
                    provider.generate_review("sys", "file1")
            # Ambiguous failure remains conservatively counted
            with self.assertRaises(GeminiBudgetExceeded):
                provider.generate_review("sys", "file2")

        # 3. Refund failure does not mask original pre-dispatch exception
        store_ref = InMemorySecurityStore(clock=_FakeClock())
        with httpx.Client(transport=httpx.MockTransport(lambda _r: _gemini_ok_response())) as client:
            provider = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=store_ref,
                daily_budget_limit=1,
            )
            with patch.object(
                client,
                "build_request",
                side_effect=ValueError("invalid payload"),
            ), patch.object(
                store_ref,
                "refund_gemini_budget",
                side_effect=RuntimeError("store down"),
            ):
                with self.assertRaises(ValueError):
                    provider.generate_review("sys", "file1")


class TestRateLimitsQuotasAndConcurrency(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = _FakeClock()
        self.store = InMemorySecurityStore(clock=self.clock)
        self.app = create_app(security_store=self.store)
        self.client = TestClient(self.app)

        self.alice = SessionRecord(
            session_id="sess-alice",
            user_id="101",
            username="alice",
            avatar_url=None,
            csrf_token="csrf-alice",
            created_at=self.clock(),
            expires_at=self.clock() + 3600,
        )
        self.bob = SessionRecord(
            session_id="sess-bob",
            user_id="202",
            username="bob",
            avatar_url=None,
            csrf_token="csrf-bob",
            created_at=self.clock(),
            expires_at=self.clock() + 3600,
        )
        self.store.create_session(self.alice, ttl_seconds=3600)
        self.store.create_session(self.bob, ttl_seconds=3600)

    def _auth_headers(self, session: SessionRecord) -> dict[str, str]:
        return {
            "Origin": ALLOWED_ORIGIN,
            "X-CSRF-Token": session.csrf_token,
        }

    def test_github_ip_rate_limit_ignores_spoofed_headers_and_stops_external_call(self) -> None:
        tight = replace(settings, rate_limit_github_per_minute=2)
        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.github.fetch_repository_info",
            return_value=_sample_repo(),
        ) as mock_fetch:
            r1 = self.client.get(
                "/api/github/repository",
                params={"owner": "acme", "repo": "demo"},
                headers={"X-Forwarded-For": "1.1.1.1"},
            )
            r2 = self.client.get(
                "/api/github/repository",
                params={"owner": "acme", "repo": "demo"},
                headers={"X-Forwarded-For": "2.2.2.2", "Forwarded": "for=3.3.3.3"},
            )
            r3 = self.client.get(
                "/api/github/repository",
                params={"owner": "acme", "repo": "demo"},
                headers={"X-Forwarded-For": "4.4.4.4"},
            )
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r3.status_code, 429)
            self.assertEqual(r3.headers.get("x-error-code"), ERROR_RATE_LIMIT)
            self.assertTrue(int(r3.headers.get("retry-after", "0")) >= 1)
            self.assertEqual(mock_fetch.call_count, 2)

            # Window reset restores access
            self.clock.advance(61)
            r4 = self.client.get(
                "/api/github/repository",
                params={"owner": "acme", "repo": "demo"},
            )
            self.assertEqual(r4.status_code, 200)

    def test_auth_ip_rate_limit(self) -> None:
        tight = replace(settings, rate_limit_auth_per_minute=2)
        with patch("app.security.rate_limiter.settings", tight):
            self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
            self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
            r3 = self.client.get("/api/auth/me")
            self.assertEqual(r3.status_code, 429)
            self.assertEqual(r3.headers.get("x-error-code"), ERROR_RATE_LIMIT)
            self.assertTrue(int(r3.headers.get("retry-after", "0")) >= 1)

    def test_file_and_repo_rate_limits_independent_and_quotas_isolated(self) -> None:
        tight = replace(
            settings,
            rate_limit_file_reviews_per_minute=10,
            rate_limit_repo_reviews_per_minute=1,
            daily_quota_file_reviews=1,
            daily_quota_repo_reviews=2,
        )
        self.client.cookies.set(settings.session_cookie_name, self.alice.session_id)
        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.review.review_file",
            return_value=_sample_file_review_payload(),
        ), patch(
            "app.api.routes.review.review_repository",
            return_value=_sample_repo_review_payload(),
        ):
            # Alice uses her 1 daily file-review quota
            r_file_1 = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers=self._auth_headers(self.alice),
            )
            r_file_2 = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers=self._auth_headers(self.alice),
            )
            self.assertEqual(r_file_1.status_code, 200)
            self.assertEqual(r_file_2.status_code, 429)
            self.assertEqual(r_file_2.headers.get("x-error-code"), ERROR_DAILY_QUOTA)
            self.assertTrue(int(r_file_2.headers.get("retry-after", "0")) >= 1)

            # Repo review has separate rate limit and quota
            r_repo_1 = self.client.post(
                "/api/review/repository",
                json={"url": "https://github.com/acme/demo"},
                headers=self._auth_headers(self.alice),
            )
            r_repo_2 = self.client.post(
                "/api/review/repository",
                json={"url": "https://github.com/acme/demo"},
                headers=self._auth_headers(self.alice),
            )
            self.assertEqual(r_repo_1.status_code, 200)
            self.assertEqual(r_repo_2.status_code, 429)
            self.assertEqual(r_repo_2.headers.get("x-error-code"), ERROR_RATE_LIMIT)

            # Bob's file-review quota is completely unaffected
            bob_client = TestClient(self.app)
            bob_client.cookies.set(settings.session_cookie_name, self.bob.session_id)
            r_bob = bob_client.post(
                "/api/review/file",
                json={"source_code": "y = 2", "file_path": "b.py"},
                headers=self._auth_headers(self.bob),
            )
            self.assertEqual(r_bob.status_code, 200)

    def test_rejected_auth_and_csrf_do_not_consume_daily_quota(self) -> None:
        tight = replace(settings, daily_quota_file_reviews=1)
        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.review.review_file",
            return_value=_sample_file_review_payload(),
        ):
            # Unauthenticated 401
            self.assertEqual(
                self.client.post(
                    "/api/review/file",
                    json={"source_code": "x = 1", "file_path": "a.py"},
                    headers={"Origin": ALLOWED_ORIGIN},
                ).status_code,
                401,
            )
            # Invalid CSRF 403
            self.client.cookies.set(settings.session_cookie_name, self.alice.session_id)
            self.assertEqual(
                self.client.post(
                    "/api/review/file",
                    json={"source_code": "x = 1", "file_path": "a.py"},
                    headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": "wrong"},
                ).status_code,
                403,
            )
            # Valid request must still succeed because rejected calls consumed 0 quota
            self.assertEqual(
                self.client.post(
                    "/api/review/file",
                    json={"source_code": "x = 1", "file_path": "a.py"},
                    headers=self._auth_headers(self.alice),
                ).status_code,
                200,
            )

    def test_global_lease_failure_releases_user_lease_and_exception_releases_both(self) -> None:
        tight = replace(
            settings,
            max_concurrent_reviews_per_user=1,
            max_concurrent_reviews_global=1,
        )
        # Pre-occupy the global lease
        held_global = self.store.acquire_concurrency_lease(
            GLOBAL_REVIEW_LEASE_KEY, limit=1, ttl_seconds=180
        )
        self.assertTrue(held_global.acquired)

        self.client.cookies.set(settings.session_cookie_name, self.alice.session_id)
        with patch("app.security.rate_limiter.settings", tight):
            r = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers=self._auth_headers(self.alice),
            )
            self.assertEqual(r.status_code, 429)
            self.assertEqual(r.headers.get("x-error-code"), ERROR_CONCURRENCY_LIMIT)

        # User lease MUST have been released when global acquisition failed
        check_user = self.store.acquire_concurrency_lease(
            f"lease:review:user:{self.alice.user_id}", limit=1, ttl_seconds=180
        )
        self.assertTrue(check_user.acquired)
        assert check_user.lease_id is not None and held_global.lease_id is not None
        self.store.release_concurrency_lease(
            f"lease:review:user:{self.alice.user_id}", check_user.lease_id
        )
        self.store.release_concurrency_lease(GLOBAL_REVIEW_LEASE_KEY, held_global.lease_id)

        # Handler exception must also release both leases
        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.review.review_file",
            side_effect=RuntimeError("boom"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    "/api/review/file",
                    json={"source_code": "x = 1", "file_path": "a.py"},
                    headers=self._auth_headers(self.alice),
                )

        u_after = self.store.acquire_concurrency_lease(
            f"lease:review:user:{self.alice.user_id}", limit=1, ttl_seconds=180
        )
        g_after = self.store.acquire_concurrency_lease(
            GLOBAL_REVIEW_LEASE_KEY, limit=1, ttl_seconds=180
        )
        self.assertTrue(u_after.acquired)
        self.assertTrue(g_after.acquired)

    def test_managed_lease_heartbeat_renews_and_stops_cleanly(self) -> None:
        store = InMemorySecurityStore(clock=self.clock)
        lease = store.acquire_concurrency_lease("lease:test", limit=1, ttl_seconds=10)
        assert lease.acquired and lease.lease_id is not None

        renewed_event = threading.Event()
        original_renew = store.renew_concurrency_lease

        def spy_renew(key: str, lease_id: str, ttl_seconds: int) -> bool:
            ok = original_renew(key, lease_id, ttl_seconds)
            if ok:
                renewed_event.set()
            return ok

        with patch.object(store, "renew_concurrency_lease", side_effect=spy_renew):
            hb = ManagedLeaseHeartbeat(
                store=store,
                leases=[("lease:test", lease.lease_id)],
                ttl_seconds=10,
                interval_seconds=0.02,
            )
            hb.start()
            self.assertTrue(renewed_event.wait(timeout=1.0))
            hb.stop()
            self.assertIsNone(hb._thread)

    def test_gemini_budget_exhaustion_returns_429_and_releases_leases(self) -> None:
        tight = replace(
            settings,
            max_concurrent_reviews_per_user=1,
            max_concurrent_reviews_global=1,
        )
        self.client.cookies.set(settings.session_cookie_name, self.alice.session_id)
        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.review.review_repository",
            side_effect=GeminiBudgetExceeded("Budget exhausted", retry_after_seconds=3600),
        ):
            r = self.client.post(
                "/api/review/repository",
                json={"url": "https://github.com/acme/demo"},
                headers=self._auth_headers(self.alice),
            )
            self.assertEqual(r.status_code, 429)
            self.assertEqual(r.headers.get("x-error-code"), ERROR_GEMINI_BUDGET)
            self.assertEqual(r.headers.get("retry-after"), "3600")

        # Both leases must be released even after budget exhaustion
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                f"lease:review:user:{self.alice.user_id}", limit=1, ttl_seconds=60
            ).acquired
        )
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                GLOBAL_REVIEW_LEASE_KEY, limit=1, ttl_seconds=60
            ).acquired
        )

    def test_repository_review_propagates_budget_exceeded_without_faking_success(self) -> None:
        tree = RepositoryTreeResponse(
            owner="acme",
            repo="demo",
            default_branch="main",
            truncated=False,
            limit_reached=False,
            total_items=3,
            ignored_items=0,
            items=[
                TreeItem(path="a.py", name="a.py", type="blob", size=50),
                TreeItem(path="b.py", name="b.py", type="blob", size=50),
                TreeItem(path="c.py", name="c.py", type="blob", size=50),
            ],
        )

        def fetch_file(owner: str, repo: str, path: str, branch: str | None) -> FileContentResponse:
            return FileContentResponse(
                owner=owner,
                repo=repo,
                branch=branch or "main",
                path=path,
                name=path.rsplit("/", 1)[-1],
                language="python",
                size=50,
                encoding="utf-8",
                is_binary=False,
                content="x = 1\n",
            )

        def exhausted_reviewer(_req):
            raise GeminiBudgetExceeded("Global daily budget reached.", retry_after_seconds=600)

        with self.assertRaises(GeminiBudgetExceeded) as ctx:
            review_repository(
                RepositoryReviewRequest(url="https://github.com/acme/demo"),
                repo_info_fetcher=lambda o, r: _sample_repo(),
                repo_tree_fetcher=lambda o, r, b: tree,
                file_fetcher=fetch_file,
                file_reviewer=exhausted_reviewer,
                static_analysis_runner=lambda *_: ([], StaticAnalysisSummary(status="skipped", tools=[])),
            )
        self.assertEqual(ctx.exception.retry_after_seconds, 600)

    def test_heartbeat_drops_lost_lease_and_never_renews_after_stop(self) -> None:
        store = InMemorySecurityStore(clock=self.clock)
        lease = store.acquire_concurrency_lease("lease:lost", limit=1, ttl_seconds=10)
        assert lease.acquired and lease.lease_id is not None

        calls = 0
        original_renew = store.renew_concurrency_lease

        def spy_renew(key: str, lease_id: str, ttl_seconds: int) -> bool:
            nonlocal calls
            calls += 1
            if calls == 1:
                # Simulate lease lost/expired
                return False
            return original_renew(key, lease_id, ttl_seconds)

        with patch.object(store, "renew_concurrency_lease", side_effect=spy_renew):
            hb = ManagedLeaseHeartbeat(
                store=store,
                leases=[("lease:lost", lease.lease_id)],
                ttl_seconds=10,
                interval_seconds=0.02,
            )
            hb.start()
            self.assertTrue(hb.lease_lost.wait(timeout=1.0))
            stopped = hb.stop(timeout=2.0)
            self.assertTrue(stopped)
            self.assertFalse(hb.is_running())
            self.assertEqual(calls, 1)
            # Idempotent repeated stop()
            self.assertTrue(hb.stop(timeout=2.0))

    def test_daily_quota_failure_releases_both_leases(self) -> None:
        tight = replace(
            settings,
            max_concurrent_reviews_per_user=1,
            max_concurrent_reviews_global=1,
            daily_quota_file_reviews=1,
        )
        # Pre-consume Alice's daily file-review quota
        self.store.check_and_increment_daily_quota(
            f"quota:review:file:user:{self.alice.user_id}", limit=1, amount=1
        )
        self.client.cookies.set(settings.session_cookie_name, self.alice.session_id)
        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.review.review_file"
        ) as mock_review:
            r = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers=self._auth_headers(self.alice),
            )
            self.assertEqual(r.status_code, 429)
            self.assertEqual(r.headers.get("x-error-code"), ERROR_DAILY_QUOTA)
            mock_review.assert_not_called()

        # Both user and global leases must be released
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                f"lease:review:user:{self.alice.user_id}", limit=1, ttl_seconds=60
            ).acquired
        )
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                GLOBAL_REVIEW_LEASE_KEY, limit=1, ttl_seconds=60
            ).acquired
        )

    def test_per_user_concurrency_limit_blocks_third_without_global_lease(self) -> None:
        tight = replace(
            settings,
            max_concurrent_reviews_per_user=2,
            max_concurrent_reviews_global=6,
        )
        user_key = f"lease:review:user:{self.alice.user_id}"
        l1 = self.store.acquire_concurrency_lease(user_key, limit=2, ttl_seconds=180)
        l2 = self.store.acquire_concurrency_lease(user_key, limit=2, ttl_seconds=180)
        self.assertTrue(l1.acquired and l2.acquired)

        self.client.cookies.set(settings.session_cookie_name, self.alice.session_id)
        with patch("app.security.rate_limiter.settings", tight), patch.object(
            self.store,
            "acquire_concurrency_lease",
            wraps=self.store.acquire_concurrency_lease,
        ) as spy_acquire:
            r = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers=self._auth_headers(self.alice),
            )
            self.assertEqual(r.status_code, 429)
            self.assertEqual(r.headers.get("x-error-code"), ERROR_CONCURRENCY_LIMIT)
            # Only user lease attempted; global lease MUST NOT be attempted
            attempted_keys = [call.kwargs.get("key") for call in spy_acquire.call_args_list]
            self.assertEqual(attempted_keys, [user_key])

    def test_options_preflight_not_rate_limited(self) -> None:
        tight = replace(
            settings,
            rate_limit_github_per_minute=1,
            rate_limit_auth_per_minute=1,
        )
        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.github.fetch_repository_info",
            return_value=_sample_repo(),
        ):
            for _ in range(3):
                opt_gh = self.client.options(
                    "/api/github/repository",
                    headers={
                        "Origin": ALLOWED_ORIGIN,
                        "Access-Control-Request-Method": "GET",
                    },
                )
                opt_auth = self.client.options(
                    "/api/auth/logout",
                    headers={
                        "Origin": ALLOWED_ORIGIN,
                        "Access-Control-Request-Method": "POST",
                    },
                )
                self.assertEqual(opt_gh.status_code, 200)
                self.assertEqual(opt_auth.status_code, 200)

            # Normal GET still gets its full limit of 1
            self.assertEqual(
                self.client.get(
                    "/api/github/repository",
                    params={"owner": "acme", "repo": "demo"},
                ).status_code,
                200,
            )
            self.assertEqual(
                self.client.get(
                    "/api/github/repository",
                    params={"owner": "acme", "repo": "demo"},
                ).status_code,
                429,
            )

    def test_repository_review_stops_unstarted_files_on_budget_exhaustion(self) -> None:
        tree = RepositoryTreeResponse(
            owner="acme",
            repo="demo",
            default_branch="main",
            truncated=False,
            limit_reached=False,
            total_items=4,
            ignored_items=0,
            items=[
                TreeItem(path=f"f{i}.py", name=f"f{i}.py", type="blob", size=50)
                for i in range(4)
            ],
        )
        called_paths: list[str] = []
        call_lock = threading.Lock()
        first_failed = threading.Event()

        def fetch_file(owner: str, repo: str, path: str, branch: str | None) -> FileContentResponse:
            return FileContentResponse(
                owner=owner,
                repo=repo,
                branch=branch or "main",
                path=path,
                name=path,
                language="python",
                size=50,
                encoding="utf-8",
                is_binary=False,
                content="x = 1\n",
            )

        def reviewer(req):
            with call_lock:
                called_paths.append(req.file_path)
            first_failed.set()
            raise GeminiBudgetExceeded("Budget reached", retry_after_seconds=300)

        single_worker = replace(settings, repo_review_max_concurrency=1)
        with patch("app.services.repository_review_service.settings", single_worker):
            with self.assertRaises(GeminiBudgetExceeded):
                review_repository(
                    RepositoryReviewRequest(url="https://github.com/acme/demo"),
                    repo_info_fetcher=lambda o, r: _sample_repo(),
                    repo_tree_fetcher=lambda o, r, b: tree,
                    file_fetcher=fetch_file,
                    file_reviewer=reviewer,
                    static_analysis_runner=lambda *_: (
                        [],
                        StaticAnalysisSummary(status="skipped", tools=[]),
                    ),
                )

        # With max_concurrency=1, only the first file runs before pending futures are cancelled
        self.assertEqual(len(called_paths), 1)

    def test_concurrent_file_review_requests_respect_daily_quota(self) -> None:
        tight = replace(
            settings,
            rate_limit_file_reviews_per_minute=20,
            daily_quota_file_reviews=2,
            max_concurrent_reviews_per_user=6,
            max_concurrent_reviews_global=6,
        )
        total = 6
        barrier = threading.Barrier(total)
        statuses: list[int] = []
        lock = threading.Lock()
        handler_calls = 0

        def fake_review(_req, **_kwargs):
            nonlocal handler_calls
            with lock:
                handler_calls += 1
            return _sample_file_review_payload()

        def worker() -> None:
            local_client = TestClient(self.app)
            local_client.cookies.set(settings.session_cookie_name, self.alice.session_id)
            barrier.wait()
            resp = local_client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers=self._auth_headers(self.alice),
            )
            with lock:
                statuses.append(resp.status_code)

        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.review.review_file",
            side_effect=fake_review,
        ):
            threads = [threading.Thread(target=worker) for _ in range(total)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(statuses.count(200), 2)
        self.assertEqual(statuses.count(429), total - 2)
        self.assertEqual(handler_calls, 2)
        # All leases released
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                f"lease:review:user:{self.alice.user_id}", limit=1, ttl_seconds=60
            ).acquired
        )
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                GLOBAL_REVIEW_LEASE_KEY, limit=1, ttl_seconds=60
            ).acquired
        )

    def test_base_exception_cleanup_stops_heartbeat_and_releases_leases(self) -> None:
        from app.security.rate_limiter import _admit_review_request

        class _ControlledCancel(BaseException):
            pass

        gen = _admit_review_request(
            store=self.store,
            session_record=self.alice,
            review_kind="file",
            per_minute_limit=10,
            daily_quota_limit=10,
        )
        admitted = next(gen)
        self.assertEqual(admitted.user_id, self.alice.user_id)

        with self.assertRaises(_ControlledCancel):
            gen.throw(_ControlledCancel("cancelled"))

        # Both leases must be released even on BaseException
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                f"lease:review:user:{self.alice.user_id}", limit=1, ttl_seconds=60
            ).acquired
        )
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                GLOBAL_REVIEW_LEASE_KEY, limit=1, ttl_seconds=60
            ).acquired
        )

    def test_lease_guard_blocks_gemini_dispatch_repo_scheduling_and_returns_503(self) -> None:
        # Test A — Lease loss wins: pause after budget reservation, mark lost, verify refund & 0 sends
        guard_a = LeaseGuard()
        store_a = InMemorySecurityStore(clock=self.clock)
        reserved_event = threading.Event()
        allow_authorize = threading.Event()
        http_calls_a = 0

        def handler_a(_req: httpx.Request) -> httpx.Response:
            nonlocal http_calls_a
            http_calls_a += 1
            return _gemini_ok_response()

        original_reserve = store_a.reserve_gemini_budget

        def pausing_reserve(*args, **kwargs):
            res = original_reserve(*args, **kwargs)
            reserved_event.set()
            allow_authorize.wait(timeout=2.0)
            return res

        def marker() -> None:
            self.assertTrue(reserved_event.wait(timeout=2.0))
            guard_a.mark_lost()
            allow_authorize.set()

        t_mark = threading.Thread(target=marker)
        with httpx.Client(transport=httpx.MockTransport(handler_a)) as client:
            provider_a = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=store_a,
                daily_budget_limit=1,
                lease_guard=guard_a,
            )
            with patch.object(
                store_a, "reserve_gemini_budget", side_effect=pausing_reserve
            ), patch.object(
                store_a, "refund_gemini_budget", wraps=store_a.refund_gemini_budget
            ) as spy_refund:
                t_mark.start()
                with self.assertRaises(ReviewLeaseLostError):
                    provider_a.generate_review("sys", "file1")
                t_mark.join(timeout=2.0)
                self.assertEqual(http_calls_a, 0)
                self.assertEqual(spy_refund.call_count, 1)

            # Refunded unit is available again under a valid guard
            valid_guard = LeaseGuard()
            provider_a_retry = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=store_a,
                daily_budget_limit=1,
                lease_guard=valid_guard,
            )
            provider_a_retry.generate_review("sys", "file1")
            self.assertEqual(http_calls_a, 1)

        # Test B — Dispatch authorization wins: mark lost after authorize, request finishes & stays counted
        guard_b = LeaseGuard()
        store_b = InMemorySecurityStore(clock=self.clock)
        http_calls_b = 0

        def handler_b(_req: httpx.Request) -> httpx.Response:
            nonlocal http_calls_b
            http_calls_b += 1
            # Lease becomes lost WHILE already-authorized request is in flight
            guard_b.mark_lost()
            return _gemini_ok_response()

        with httpx.Client(transport=httpx.MockTransport(handler_b)) as client:
            provider_b = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=store_b,
                daily_budget_limit=2,
                lease_guard=guard_b,
            )
            result = provider_b.generate_review("sys", "file1")
            self.assertIn("overall_status", result)
            self.assertEqual(http_calls_b, 1)
            # Subsequent dispatch fails and does NOT refund the already-authorized unit
            with self.assertRaises(ReviewLeaseLostError):
                provider_b.generate_review("sys", "file2")
            self.assertEqual(http_calls_b, 1)
            # Only 1 budget unit remains out of 2 (first stayed counted)
            r_check = store_b.reserve_gemini_budget(GEMINI_DAILY_BUDGET_KEY, limit=2)
            self.assertTrue(r_check.allowed)
            self.assertEqual(r_check.used, 2)

        # Test C — Concurrent contention: mark_lost and authorize_dispatch strictly serialized
        for _ in range(50):
            guard_c = LeaseGuard()
            barrier = threading.Barrier(2)
            authorized_flag: list[bool] = []
            mark_finished = threading.Event()
            auth_won_before_loss: list[bool] = []

            def lose_worker() -> None:
                barrier.wait()
                guard_c.mark_lost()
                mark_finished.set()

            def auth_worker() -> None:
                barrier.wait()
                # If authorize_dispatch runs after mark_lost completed, it must return False
                ok = guard_c.authorize_dispatch(
                    on_authorized=lambda: auth_won_before_loss.append(not mark_finished.is_set())
                )
                authorized_flag.append(ok)

            t1 = threading.Thread(target=lose_worker)
            t2 = threading.Thread(target=auth_worker)
            t1.start()
            t2.start()
            t1.join(timeout=2.0)
            t2.join(timeout=2.0)
            self.assertTrue(guard_c.is_lost())
            if authorized_flag[0]:
                self.assertEqual(auth_won_before_loss, [True])
            else:
                self.assertEqual(auth_won_before_loss, [])

        # Test D — Repository propagation: all workers share same guard; lease loss stops unstarted files
        guard_d = LeaseGuard()
        guard_d.mark_lost()
        tree = RepositoryTreeResponse(
            owner="acme",
            repo="demo",
            default_branch="main",
            truncated=False,
            limit_reached=False,
            total_items=3,
            ignored_items=0,
            items=[
                TreeItem(path=f"f{i}.py", name=f"f{i}.py", type="blob", size=50)
                for i in range(3)
            ],
        )
        reviewed: list[str] = []

        def fetch_file(owner: str, repo: str, path: str, branch: str | None) -> FileContentResponse:
            return FileContentResponse(
                owner=owner,
                repo=repo,
                branch=branch or "main",
                path=path,
                name=path,
                language="python",
                size=50,
                encoding="utf-8",
                is_binary=False,
                content="x = 1\n",
            )

        with self.assertRaises(ReviewLeaseLostError):
            review_repository(
                RepositoryReviewRequest(url="https://github.com/acme/demo"),
                repo_info_fetcher=lambda o, r: _sample_repo(),
                repo_tree_fetcher=lambda o, r, b: tree,
                file_fetcher=fetch_file,
                file_reviewer=lambda req: reviewed.append(req.file_path),
                lease_guard=guard_d,
                static_analysis_runner=lambda *_: (
                    [],
                    StaticAnalysisSummary(status="skipped", tools=[]),
                ),
            )
        self.assertEqual(reviewed, [])

        # Test E — Backward compatibility: callers without LeaseGuard still work
        store_e = InMemorySecurityStore(clock=self.clock)
        with httpx.Client(transport=httpx.MockTransport(lambda _r: _gemini_ok_response())) as client:
            provider_e = GeminiReviewProvider(
                api_key="fake-key",
                model="gemini-2.5-flash",
                client=client,
                security_store=store_e,
                daily_budget_limit=2,
            )
            self.assertIn("overall_status", provider_e.generate_review("sys", "file1"))

        # Route maps ReviewLeaseLostError to HTTP 503 and releases leases
        tight = replace(
            settings,
            max_concurrent_reviews_per_user=1,
            max_concurrent_reviews_global=1,
        )
        self.client.cookies.set(settings.session_cookie_name, self.alice.session_id)
        with patch("app.security.rate_limiter.settings", tight), patch(
            "app.api.routes.review.review_file",
            side_effect=ReviewLeaseLostError("lease lost"),
        ):
            r = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers=self._auth_headers(self.alice),
            )
            self.assertEqual(r.status_code, 503)

        self.assertTrue(
            self.store.acquire_concurrency_lease(
                f"lease:review:user:{self.alice.user_id}", limit=1, ttl_seconds=60
            ).acquired
        )
        self.assertTrue(
            self.store.acquire_concurrency_lease(
                GLOBAL_REVIEW_LEASE_KEY, limit=1, ttl_seconds=60
            ).acquired
        )


if __name__ == "__main__":
    unittest.main()

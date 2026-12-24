import hmac
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app
from app.security.dependencies import normalize_origin
from app.security.in_memory_store import InMemorySecurityStore
from app.security.store import SessionRecord

ALLOWED_ORIGIN = "http://localhost:5173"


class _FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestReviewAuthAndCsrfProtection(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = _FakeClock()
        self.store = InMemorySecurityStore(clock=self.clock)
        self.app = create_app(security_store=self.store)
        self.client = TestClient(self.app)

        self.user_a = SessionRecord(
            session_id="sess-user-a",
            user_id="101",
            username="alice",
            avatar_url=None,
            csrf_token="csrf-token-alice",
            created_at=self.clock(),
            expires_at=self.clock() + 3600,
        )
        self.user_b = SessionRecord(
            session_id="sess-user-b",
            user_id="202",
            username="bob",
            avatar_url=None,
            csrf_token="csrf-token-bob",
            created_at=self.clock(),
            expires_at=self.clock() + 3600,
        )
        self.store.create_session(self.user_a, ttl_seconds=3600)
        self.store.create_session(self.user_b, ttl_seconds=3600)

    def _set_user_a(self) -> None:
        self.client.cookies.set(settings.session_cookie_name, self.user_a.session_id)

    def test_file_and_repo_review_require_auth_without_invoking_services(self) -> None:
        with patch("app.api.routes.review.review_file") as mock_file, patch(
            "app.api.routes.review.review_repository"
        ) as mock_repo:
            r_file = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": "csrf-token-alice"},
            )
            r_repo = self.client.post(
                "/api/review/repository",
                json={"url": "https://github.com/acme/demo"},
                headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": "csrf-token-alice"},
            )
            self.assertEqual(r_file.status_code, 401)
            self.assertEqual(r_repo.status_code, 401)
            mock_file.assert_not_called()
            mock_repo.assert_not_called()

    def test_invalid_and_expired_sessions_return_401(self) -> None:
        self.client.cookies.set(settings.session_cookie_name, "nonexistent-session")
        resp = self.client.post(
            "/api/review/file",
            json={"source_code": "x = 1", "file_path": "a.py"},
            headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": "csrf-token-alice"},
        )
        self.assertEqual(resp.status_code, 401)

        # Valid session expires -> returns 401 even with old valid CSRF token
        self._set_user_a()
        self.clock.advance(3601)
        resp_exp = self.client.post(
            "/api/review/file",
            json={"source_code": "x = 1", "file_path": "a.py"},
            headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": self.user_a.csrf_token},
        )
        self.assertEqual(resp_exp.status_code, 401)

    def test_csrf_missing_invalid_and_cross_user_return_403(self) -> None:
        self._set_user_a()
        with patch("app.api.routes.review.review_file") as mock_file:
            # Missing CSRF token
            r1 = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers={"Origin": ALLOWED_ORIGIN},
            )
            # Wrong CSRF token
            r2 = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": "bad-token"},
            )
            # Token belonging to User B's session
            r3 = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": self.user_b.csrf_token},
            )
            self.assertEqual(r1.status_code, 403)
            self.assertEqual(r2.status_code, 403)
            self.assertEqual(r3.status_code, 403)
            mock_file.assert_not_called()

    def test_csrf_uses_constant_time_compare_digest(self) -> None:
        self._set_user_a()
        with patch(
            "app.security.dependencies.hmac.compare_digest",
            wraps=hmac.compare_digest,
        ) as spy, patch("app.api.routes.review.review_file") as mock_file:
            mock_file.return_value = {
                "summary": "ok",
                "overall_status": "passed",
                "findings": [],
                "static_analysis": None,
            }
            resp = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": self.user_a.csrf_token},
            )
            self.assertEqual(resp.status_code, 200)
            spy.assert_called_once_with(self.user_a.csrf_token, self.user_a.csrf_token)

    def test_normalize_origin_rejects_malformed_userinfo_and_invalid_ports(self) -> None:
        invalid_inputs = [
            "null",
            "https://[invalid",
            "https://trusted.example.com:abc",
            "https://trusted.example.com:99999",
            "https://attacker.example@localhost:5173",
            "https://user:pass@localhost:5173",
            "https://trusted.example.com/path",
            "*",
        ]
        for raw in invalid_inputs:
            with self.subTest(raw=raw):
                self.assertIsNone(normalize_origin(raw))

        self.assertEqual(normalize_origin("http://localhost:5173"), "http://localhost:5173")
        self.assertEqual(normalize_origin("http://localhost:5173/"), "http://localhost:5173")
        self.assertEqual(
            normalize_origin("https://app.example.com:443"),
            "https://app.example.com:443",
        )

    def test_origin_validation_rejects_missing_untrusted_and_lookalike_origins(self) -> None:
        self._set_user_a()
        bad_origins = [
            None,
            "null",
            "https://[invalid",
            "https://trusted.example.com:abc",
            "https://trusted.example.com:99999",
            "https://attacker.example@localhost:5173",
            "https://user:pass@localhost:5173",
            "https://trusted.example.com/path",
            "https://evil.example.com",
            "http://localhost:5173.evil.com",
            "http://localhost:5173/extra-path",
            "http://localhost:9999",
            "*",
        ]
        with patch("app.api.routes.review.review_file") as mock_file:
            for origin in bad_origins:
                headers = {
                    "X-CSRF-Token": self.user_a.csrf_token,
                    "X-Forwarded-Host": "localhost:5173",
                    "Referer": "http://localhost:5173/",
                }
                if origin is not None:
                    headers["Origin"] = origin
                with self.subTest(origin=origin):
                    resp = self.client.post(
                        "/api/review/file",
                        json={"source_code": "x = 1", "file_path": "a.py"},
                        headers=headers,
                    )
                    self.assertEqual(resp.status_code, 403)
            mock_file.assert_not_called()

    def test_repository_review_csrf_and_origin_protection(self) -> None:
        self._set_user_a()
        payload = {"url": "https://github.com/acme/demo"}
        with patch("app.api.routes.review.review_repository") as mock_repo:
            # Missing CSRF token -> 403
            r_missing = self.client.post(
                "/api/review/repository",
                json=payload,
                headers={"Origin": ALLOWED_ORIGIN},
            )
            # Invalid CSRF token -> 403
            r_invalid = self.client.post(
                "/api/review/repository",
                json=payload,
                headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": "wrong-token"},
            )
            # Untrusted Origin -> 403
            r_bad_origin = self.client.post(
                "/api/review/repository",
                json=payload,
                headers={
                    "Origin": "https://evil.example.com",
                    "X-CSRF-Token": self.user_a.csrf_token,
                },
            )
            self.assertEqual(r_missing.status_code, 403)
            self.assertEqual(r_invalid.status_code, 403)
            self.assertEqual(r_bad_origin.status_code, 403)
            mock_repo.assert_not_called()

            # Valid session + allowed Origin + matching CSRF -> 200
            mock_repo.return_value = {
                "repository": {
                    "name": "demo",
                    "owner": "acme",
                    "full_name": "acme/demo",
                    "description": "Demo repo",
                    "stars": 1,
                    "forks": 0,
                    "language": "Python",
                    "default_branch": "main",
                    "html_url": "https://github.com/acme/demo",
                    "updated_at": "2026-12-20T00:00:00Z",
                    "visibility": "public",
                    "is_private": False,
                },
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
            r_ok = self.client.post(
                "/api/review/repository",
                json=payload,
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "X-CSRF-Token": self.user_a.csrf_token,
                },
            )
            self.assertEqual(r_ok.status_code, 200)
            mock_repo.assert_called_once()

    def test_auth_me_cache_control_and_unauthenticated_no_csrf(self) -> None:
        # Unauthenticated response must return 401 without exposing a CSRF token
        unauth_resp = self.client.get("/api/auth/me")
        self.assertEqual(unauth_resp.status_code, 401)
        self.assertNotIn("csrf_token", unauth_resp.text)

        # Authenticated response must include Cache-Control: no-store
        self._set_user_a()
        auth_resp = self.client.get("/api/auth/me")
        self.assertEqual(auth_resp.status_code, 200)
        self.assertEqual(auth_resp.headers.get("cache-control"), "no-store")
        self.assertEqual(auth_resp.json().get("csrf_token"), self.user_a.csrf_token)

    def test_cors_preflight_allows_csrf_header_for_explicit_origin(self) -> None:
        resp = self.client.options(
            "/api/review/file",
            headers={
                "Origin": ALLOWED_ORIGIN,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type,X-CSRF-Token",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("access-control-allow-origin"), ALLOWED_ORIGIN)
        self.assertEqual(resp.headers.get("access-control-allow-credentials"), "true")
        allow_headers = (resp.headers.get("access-control-allow-headers") or "").lower()
        self.assertIn("x-csrf-token", allow_headers)

    def test_cors_exposes_retry_after_and_error_code_for_allowed_origin(self) -> None:
        self._set_user_a()
        with patch("app.api.routes.review.review_file") as mock_file:
            mock_file.return_value = {
                "summary": "ok",
                "overall_status": "passed",
                "findings": [],
                "static_analysis": None,
            }
            resp = self.client.post(
                "/api/review/file",
                json={"source_code": "x = 1", "file_path": "a.py"},
                headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": self.user_a.csrf_token},
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("access-control-allow-origin"), ALLOWED_ORIGIN)
        self.assertEqual(resp.headers.get("access-control-allow-credentials"), "true")
        exposed = {
            h.strip().lower()
            for h in (resp.headers.get("access-control-expose-headers") or "").split(",")
            if h.strip()
        }
        self.assertIn("retry-after", exposed)
        self.assertIn("x-error-code", exposed)

        # Untrusted origin must not receive Access-Control-Allow-Origin
        bad_resp = self.client.post(
            "/api/review/file",
            json={"source_code": "x = 1", "file_path": "a.py"},
            headers={"Origin": "https://evil.example.com", "X-CSRF-Token": self.user_a.csrf_token},
        )
        self.assertEqual(bad_resp.status_code, 403)
        self.assertIsNone(bad_resp.headers.get("access-control-allow-origin"))

    def test_logout_csrf_and_origin_protection(self) -> None:
        self._set_user_a()
        # Missing CSRF
        self.assertEqual(
            self.client.post("/api/auth/logout", headers={"Origin": ALLOWED_ORIGIN}).status_code,
            403,
        )
        # Invalid Origin
        self.assertEqual(
            self.client.post(
                "/api/auth/logout",
                headers={
                    "Origin": "https://evil.example.com",
                    "X-CSRF-Token": self.user_a.csrf_token,
                },
            ).status_code,
            403,
        )
        # Session must still be active after rejected logout attempts
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

        # Valid logout succeeds and invalidates session
        self.assertEqual(
            self.client.post(
                "/api/auth/logout",
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "X-CSRF-Token": self.user_a.csrf_token,
                },
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        # Repeated logout without active session stays safely idempotent
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)


if __name__ == "__main__":
    unittest.main()

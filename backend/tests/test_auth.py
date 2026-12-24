import base64
from dataclasses import replace
import hashlib
import hmac
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient

from app.api.routes.auth import OAUTH_STATE_COOKIE_NAME, OAUTH_STATE_COOKIE_PATH
from app.core.config import settings
from app.main import create_app
from app.security.in_memory_store import InMemorySecurityStore
from app.security.store import SessionRecord
from app.services.auth_service import (
    OAuthProviderError,
    OAuthStateError,
    build_authorization_url,
    exchange_code_and_create_session,
    generate_pkce_pair,
    verify_oauth_state_binding,
)


class _FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


class TestOAuthService(unittest.TestCase):
    def test_pkce_s256_pair_matches_sha256_challenge(self) -> None:
        verifier, challenge = generate_pkce_pair()
        expected = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        self.assertGreaterEqual(len(verifier), 43)
        self.assertEqual(challenge, expected)
        self.assertNotIn("=", challenge)

    def test_verify_oauth_state_binding_uses_compare_digest(self) -> None:
        with patch("app.services.auth_service.hmac.compare_digest", wraps=hmac.compare_digest) as spy:
            self.assertEqual(verify_oauth_state_binding("abc", "abc"), "abc")
            spy.assert_called_once_with("abc", "abc")

        with self.assertRaises(OAuthStateError):
            verify_oauth_state_binding(None, "abc")
        with self.assertRaises(OAuthStateError):
            verify_oauth_state_binding("abc", None)
        with self.assertRaises(OAuthStateError):
            verify_oauth_state_binding("abc", "xyz")

    def test_build_authorization_url_stores_state_and_pkce(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)

        url, returned_state = build_authorization_url(
            store,
            client_id="client-123",
            client_secret="secret-xyz",
            redirect_uri="http://localhost:5173/api/auth/callback",
            state_ttl=600,
            now=clock(),
        )
        parsed = urlparse(url)
        params = parse_qs(parsed.query)

        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "github.com")
        self.assertEqual(parsed.path, "/login/oauth/authorize")
        self.assertEqual(params["scope"], ["read:user"])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(params["client_id"], ["client-123"])
        self.assertEqual(
            params["redirect_uri"], ["http://localhost:5173/api/auth/callback"]
        )
        self.assertEqual(params["state"][0], returned_state)

        stored = store.consume_oauth_state(returned_state)
        self.assertIsNotNone(stored)
        expected_challenge = (
            base64.urlsafe_b64encode(
                hashlib.sha256(stored.code_verifier.encode("ascii")).digest()
            )
            .rstrip(b"=")
            .decode("ascii")
        )
        self.assertEqual(params["code_challenge"][0], expected_challenge)

    def test_exchange_code_sends_verifier_and_discards_access_token(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)

        _auth_url, state = build_authorization_url(
            store,
            client_id="cid",
            client_secret="csec",
            redirect_uri="http://localhost:5173/api/auth/callback",
            state_ttl=600,
            now=clock(),
        )
        captured_token_form: dict[str, list[str]] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/login/oauth/access_token":
                body = request.content.decode("utf-8")
                captured_token_form.update(parse_qs(body))
                return httpx.Response(200, json={"access_token": "gho_temp_secret_tok"})
            if request.url.path == "/user":
                self.assertEqual(
                    request.headers.get("authorization"),
                    "Bearer gho_temp_secret_tok",
                )
                return httpx.Response(
                    200,
                    json={
                        "id": 42,
                        "login": "octocat",
                        "avatar_url": "https://avatars.githubusercontent.com/u/42",
                    },
                )
            return httpx.Response(404)

        with _mock_client(handler) as client:
            session = exchange_code_and_create_session(
                store,
                code="code-123",
                state=state,
                client_id="cid",
                client_secret="csec",
                redirect_uri="http://localhost:5173/api/auth/callback",
                session_ttl=3600,
                client=client,
                now=clock(),
            )

        self.assertIn("code_verifier", captured_token_form)
        self.assertEqual(session.user_id, "42")
        self.assertEqual(session.username, "octocat")
        self.assertNotIn("gho_temp_secret_tok", repr(session))

        # Reusing the same state must fail
        with _mock_client(handler) as client:
            with self.assertRaises(OAuthStateError):
                exchange_code_and_create_session(
                    store,
                    code="code-123",
                    state=state,
                    client_id="cid",
                    client_secret="csec",
                    client=client,
                    now=clock(),
                )

    def test_expired_state_and_missing_code_rejected(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)
        _url, state = build_authorization_url(
            store,
            client_id="cid",
            client_secret="csec",
            redirect_uri="http://localhost:5173/api/auth/callback",
            state_ttl=60,
            now=clock(),
        )
        clock.advance(61)

        with self.assertRaises(OAuthStateError):
            exchange_code_and_create_session(
                store,
                code="code-123",
                state=state,
                client_id="cid",
                client_secret="csec",
                now=clock(),
            )

        _url2, state2 = build_authorization_url(
            store,
            client_id="cid",
            client_secret="csec",
            redirect_uri="http://localhost:5173/api/auth/callback",
            state_ttl=60,
            now=clock(),
        )
        with self.assertRaises(OAuthStateError):
            exchange_code_and_create_session(
                store,
                code="   ",
                state=state2,
                client_id="cid",
                client_secret="csec",
                now=clock(),
            )

    def test_token_exchange_and_profile_failures_and_timeouts(self) -> None:
        clock = _FakeClock()
        store = InMemorySecurityStore(clock=clock)

        _u1, state1 = build_authorization_url(
            store, client_id="c", client_secret="s", redirect_uri="http://localhost/cb", now=clock()
        )
        with _mock_client(lambda _r: httpx.Response(200, json={"error": "bad_verification_code"})) as client:
            with self.assertRaises(OAuthProviderError):
                exchange_code_and_create_session(
                    store, code="bad", state=state1, client_id="c", client_secret="s", client=client
                )

        _u2, state2 = build_authorization_url(
            store, client_id="c", client_secret="s", redirect_uri="http://localhost/cb", now=clock()
        )

        def fail_profile(req: httpx.Request) -> httpx.Response:
            if req.url.path == "/login/oauth/access_token":
                return httpx.Response(200, json={"access_token": "tok"})
            return httpx.Response(500)

        with _mock_client(fail_profile) as client:
            with self.assertRaises(OAuthProviderError):
                exchange_code_and_create_session(
                    store, code="ok", state=state2, client_id="c", client_secret="s", client=client
                )

        _u3, state3 = build_authorization_url(
            store, client_id="c", client_secret="s", redirect_uri="http://localhost/cb", now=clock()
        )

        def timeout_token(req: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timeout", request=req)

        with _mock_client(timeout_token) as client:
            with self.assertRaises(OAuthProviderError):
                exchange_code_and_create_session(
                    store, code="ok", state=state3, client_id="c", client_secret="s", client=client
                )

        _u4, state4 = build_authorization_url(
            store, client_id="c", client_secret="s", redirect_uri="http://localhost/cb", now=clock()
        )

        def timeout_profile(req: httpx.Request) -> httpx.Response:
            if req.url.path == "/login/oauth/access_token":
                return httpx.Response(200, json={"access_token": "tok"})
            raise httpx.ReadTimeout("timeout", request=req)

        with _mock_client(timeout_profile) as client:
            with self.assertRaises(OAuthProviderError):
                exchange_code_and_create_session(
                    store, code="ok", state=state4, client_id="c", client_secret="s", client=client
                )


class TestAuthRoutesAndProductionGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = _FakeClock()
        self.store = InMemorySecurityStore(clock=self.clock)
        self.app = create_app(security_store=self.store)
        self.client = TestClient(self.app)

    def _start_login(self) -> tuple[str, str]:
        fake_settings = replace(
            settings,
            github_oauth_client_id="cid",
            github_oauth_client_secret="csec",
        )
        with patch("app.services.auth_service.settings", fake_settings):
            login_resp = self.client.get("/api/auth/login", follow_redirects=False)
        self.assertEqual(login_resp.status_code, 302)
        state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
        return state, login_resp.headers["set-cookie"]

    def _assert_correlation_cookie_cleared(self, response) -> None:
        set_cookie_headers = response.headers.get_list("set-cookie")
        self.assertTrue(
            any(
                f"{OAUTH_STATE_COOKIE_NAME}=" in header
                and "Max-Age=0" in header
                and f"Path={OAUTH_STATE_COOKIE_PATH}" in header
                for header in set_cookie_headers
            ),
            f"Expected cleared correlation cookie in {set_cookie_headers}",
        )

    def test_login_unconfigured_returns_503(self) -> None:
        fake_settings = replace(settings, github_oauth_client_id=None)
        with patch("app.services.auth_service.settings", fake_settings):
            resp = self.client.get("/api/auth/login", follow_redirects=False)
        self.assertEqual(resp.status_code, 503)

    def test_login_sets_correlation_cookie_with_expected_attributes(self) -> None:
        state, set_cookie = self._start_login()
        self.assertIn(f"{OAUTH_STATE_COOKIE_NAME}={state}", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=lax", set_cookie)
        self.assertIn(f"Path={OAUTH_STATE_COOKIE_PATH}", set_cookie)
        self.assertIn(f"Max-Age={settings.oauth_state_ttl_seconds}", set_cookie)

    def test_callback_missing_or_mismatched_cookie_rejects_without_consuming_state(self) -> None:
        state, _ = self._start_login()

        # Missing correlation cookie
        fresh_client = TestClient(self.app)
        resp_missing = fresh_client.get(
            "/api/auth/callback",
            params={"code": "abc", "state": state},
            follow_redirects=False,
        )
        self.assertEqual(resp_missing.status_code, 400)
        self._assert_correlation_cookie_cleared(resp_missing)

        # Mismatched correlation cookie (login CSRF attempt)
        attacker_client = TestClient(self.app)
        attacker_client.cookies.set(
            OAUTH_STATE_COOKIE_NAME,
            "different-browser-state",
            path=OAUTH_STATE_COOKIE_PATH,
        )
        resp_mismatch = attacker_client.get(
            "/api/auth/callback",
            params={"code": "abc", "state": state},
            follow_redirects=False,
        )
        self.assertEqual(resp_mismatch.status_code, 400)
        self._assert_correlation_cookie_cleared(resp_mismatch)

        # Legitimate state MUST still be intact in the store
        self.assertIsNotNone(self.store.consume_oauth_state(state))

    def test_callback_denial_respects_browser_binding_and_clears_cookie(self) -> None:
        state, _ = self._start_login()

        # Wrong correlation cookie on denial must NOT consume legitimate state
        wrong_client = TestClient(self.app)
        wrong_client.cookies.set(
            OAUTH_STATE_COOKIE_NAME,
            "wrong-state",
            path=OAUTH_STATE_COOKIE_PATH,
        )
        bad_denial = wrong_client.get(
            "/api/auth/callback",
            params={"error": "access_denied", "state": state},
            follow_redirects=False,
        )
        self.assertEqual(bad_denial.status_code, 400)
        self._assert_correlation_cookie_cleared(bad_denial)

        # Valid browser-bound denial consumes state and clears cookie
        good_denial = self.client.get(
            "/api/auth/callback",
            params={"error": "access_denied", "state": state},
            follow_redirects=False,
        )
        self.assertEqual(good_denial.status_code, 400)
        self._assert_correlation_cookie_cleared(good_denial)
        self.assertIsNone(self.store.consume_oauth_state(state))

    def test_full_callback_me_expiry_logout_and_no_open_redirect(self) -> None:
        state, _ = self._start_login()

        def mock_exchange(store, **kwargs):
            sess = SessionRecord(
                session_id="opaque-session-id-xyz",
                user_id="99",
                username="devuser",
                avatar_url="https://avatars.githubusercontent.com/u/99",
                csrf_token="internal-csrf",
                created_at=self.clock(),
                expires_at=self.clock() + 3600,
            )
            store.create_session(sess, ttl_seconds=3600)
            return sess

        with patch(
            "app.api.routes.auth.exchange_code_and_create_session",
            side_effect=mock_exchange,
        ):
            cb_resp = self.client.get(
                "/api/auth/callback",
                params={
                    "code": "abc",
                    "state": state,
                    "redirect": "https://evil.example.com",
                },
                follow_redirects=False,
            )

        self.assertEqual(cb_resp.status_code, 302)
        self.assertEqual(cb_resp.headers["location"], settings.frontend_app_url)
        self._assert_correlation_cookie_cleared(cb_resp)

        set_cookies = " ; ".join(cb_resp.headers.get_list("set-cookie"))
        self.assertIn(f"{settings.session_cookie_name}=opaque-session-id-xyz", set_cookies)
        self.assertIn("HttpOnly", set_cookies)
        self.assertIn("SameSite=lax", set_cookies)

        # Missing cookie -> 401
        self.assertEqual(TestClient(self.app).get("/api/auth/me").status_code, 401)

        # Active cookie -> authenticated profile with csrf_token, never leaks session_id
        me_resp = self.client.get("/api/auth/me")
        self.assertEqual(me_resp.status_code, 200)
        body = me_resp.json()
        self.assertEqual(
            body,
            {
                "user_id": "99",
                "username": "devuser",
                "avatar_url": "https://avatars.githubusercontent.com/u/99",
                "csrf_token": "internal-csrf",
            },
        )
        self.assertNotIn("opaque-session-id-xyz", me_resp.text)

        # Active logout without CSRF/Origin is rejected (403)
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 403)

        # Valid logout with Origin + CSRF deletes session
        logout_resp = self.client.post(
            "/api/auth/logout",
            headers={
                "Origin": "http://localhost:5173",
                "X-CSRF-Token": "internal-csrf",
            },
        )
        self.assertEqual(logout_resp.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

        # Repeated logout with no active session remains safely idempotent
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)

        # Expired session -> 401 on /api/auth/me
        expired_sess = SessionRecord(
            session_id="expired-session-id",
            user_id="99",
            username="devuser",
            avatar_url=None,
            csrf_token="expired-csrf",
            created_at=self.clock(),
            expires_at=self.clock() + 10,
        )
        self.store.create_session(expired_sess, ttl_seconds=10)
        self.client.cookies.set(settings.session_cookie_name, "expired-session-id")
        self.clock.advance(11)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_callback_unexpected_exception_returns_safe_500_and_clears_cookie(self) -> None:
        state, _ = self._start_login()
        with patch(
            "app.api.routes.auth.exchange_code_and_create_session",
            side_effect=RuntimeError("sensitive-token-and-traceback"),
        ):
            resp = self.client.get(
                "/api/auth/callback",
                params={"code": "abc", "state": state},
                follow_redirects=False,
            )
        self.assertEqual(resp.status_code, 500)
        self.assertEqual(
            resp.json(),
            {"detail": "An unexpected internal server error occurred."},
        )
        self.assertNotIn("sensitive-token-and-traceback", resp.text)
        self._assert_correlation_cookie_cleared(resp)

    def test_production_guard_blocks_default_and_explicit_in_memory_store(self) -> None:
        from app.security.store import SecurityStore

        class _FakeSharedStore(SecurityStore):
            def save_oauth_state(self, state, record, ttl_seconds): pass
            def consume_oauth_state(self, state): return None
            def create_session(self, record, ttl_seconds): pass
            def get_session(self, session_id): return None
            def delete_session(self, session_id): pass
            def check_rate_limit(self, key, limit, window_seconds): raise NotImplementedError
            def check_and_increment_daily_quota(self, key, limit, amount=1): raise NotImplementedError
            def acquire_concurrency_lease(self, key, limit, ttl_seconds): raise NotImplementedError
            def renew_concurrency_lease(self, key, lease_id, ttl_seconds): return False
            def release_concurrency_lease(self, key, lease_id): pass
            def reserve_gemini_budget(self, key, limit, reservation_id=None): raise NotImplementedError
            def settle_gemini_budget(self, reservation_id): return False
            def refund_gemini_budget(self, reservation_id): return False

        prod_no_opt_in = replace(
            settings,
            environment="production",
            cors_origins=["https://app.example.com"],
            frontend_app_url="https://app.example.com",
            github_oauth_redirect_uri="https://api.example.com/api/auth/callback",
            github_oauth_client_id="gh-prod-client-id",
            github_oauth_client_secret="gh-prod-client-secret-value",
            session_cookie_secure=True,
            allow_in_memory_store_in_production=False,
        )
        # 1. Production + default in-memory store + opt-in false -> rejected
        with patch("app.main.settings", prod_no_opt_in):
            with self.assertRaises(RuntimeError):
                create_app()

        # 2. Production + explicitly injected InMemorySecurityStore + opt-in false -> rejected
        with patch("app.main.settings", prod_no_opt_in):
            with self.assertRaises(RuntimeError):
                create_app(security_store=self.store)

        # 3. Production + explicitly injected InMemorySecurityStore + opt-in true -> allowed
        prod_opt_in = replace(
            prod_no_opt_in,
            allow_in_memory_store_in_production=True,
        )
        with patch("app.main.settings", prod_opt_in):
            opt_in_app = create_app(security_store=self.store)
            self.assertIs(opt_in_app.state.security_store, self.store)

        # 4. Production + injected shared store -> allowed
        shared = _FakeSharedStore()
        with patch("app.main.settings", prod_no_opt_in):
            prod_app = create_app(security_store=shared)
            self.assertIs(prod_app.state.security_store, shared)

        # 5. Development + in-memory store -> allowed
        dev_settings = replace(settings, environment="development")
        with patch("app.main.settings", dev_settings):
            dev_app = create_app(security_store=self.store)
            self.assertIs(dev_app.state.security_store, self.store)

    def test_wildcard_cors_rejected_with_credentials(self) -> None:
        fake_settings = replace(settings, cors_origins=["*"])
        with patch("app.main.settings", fake_settings):
            with self.assertRaises(ValueError):
                create_app(security_store=self.store)


if __name__ == "__main__":
    unittest.main()

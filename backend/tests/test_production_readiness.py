import unittest
from dataclasses import replace
from http.cookies import SimpleCookie
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.config import settings, validate_production_settings
from app.main import create_app
from app.security.in_memory_store import InMemorySecurityStore
from app.security.redis_store import RedisSecurityStore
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


def _valid_prod_settings(**overrides):
    base = replace(
        settings,
        environment="production",
        cors_origins=["https://app.prsentinel.example"],
        frontend_app_url="https://app.prsentinel.example",
        github_oauth_redirect_uri="https://api.prsentinel.example/api/auth/callback",
        github_oauth_client_id="gh-prod-client-id-123",
        github_oauth_client_secret="gh-prod-client-secret-456",
        gemini_api_key="real-looking-test-key-value",
        session_cookie_secure=True,
        allow_in_memory_store_in_production=False,
    )
    return replace(base, **overrides)


class TestProductionConfigurationValidation(unittest.TestCase):
    def test_valid_production_settings_accepted(self) -> None:
        prod = _valid_prod_settings()
        validate_production_settings(prod)

    def test_missing_and_placeholder_oauth_credentials_rejected_without_leak(self) -> None:
        for bad_id in (None, "", "   ", "changeme", "your_client_id", "<client-id>"):
            with self.subTest(client_id=bad_id):
                prod = _valid_prod_settings(github_oauth_client_id=bad_id)
                with self.assertRaises(ValueError) as ctx:
                    validate_production_settings(prod)
                self.assertIn("GITHUB_OAUTH_CLIENT_ID", str(ctx.exception))
                if bad_id and bad_id.strip():
                    self.assertNotIn(bad_id.strip(), str(ctx.exception))

        for bad_secret in (None, "", "   ", "placeholder_secret_xyz", "your_github_secret", "<secret>"):
            with self.subTest(client_secret=bad_secret):
                prod = _valid_prod_settings(github_oauth_client_secret=bad_secret)
                with self.assertRaises(ValueError) as ctx:
                    validate_production_settings(prod)
                self.assertIn("GITHUB_OAUTH_CLIENT_SECRET", str(ctx.exception))
                if bad_secret and bad_secret.strip():
                    self.assertNotIn(bad_secret.strip(), str(ctx.exception))

    def test_placeholder_gemini_key_rejected_without_leak(self) -> None:
        sentinel = "your_gemini_api_key_here"
        prod = _valid_prod_settings(gemini_api_key=sentinel)
        with self.assertRaises(ValueError) as ctx:
            validate_production_settings(prod)
        self.assertIn("GEMINI_API_KEY", str(ctx.exception))
        self.assertNotIn(sentinel, str(ctx.exception))

    def test_non_https_and_localhost_urls_rejected_in_production(self) -> None:
        cases = [
            {"cors_origins": []},
            {"cors_origins": ["http://app.prsentinel.example"]},
            {"cors_origins": ["https://localhost:5173"]},
            {"cors_origins": ["https://127.0.0.1:5173"]},
            {"cors_origins": ["https://127.0.0.2:5173"]},
            {"cors_origins": ["https://[::1]:5173"]},
            {"cors_origins": ["https://[::ffff:127.0.0.1]:5173"]},
            {"cors_origins": ["https://0.0.0.0:5173"]},
            {"cors_origins": ["https://app.prsentinel.example/subpath"]},
            {"cors_origins": ["https://user:pass@app.prsentinel.example"]},
            {"frontend_app_url": "http://app.prsentinel.example"},
            {"frontend_app_url": "https://localhost:5173"},
            {"github_oauth_redirect_uri": "http://api.prsentinel.example/api/auth/callback"},
            {"github_oauth_redirect_uri": "https://127.0.0.1:8000/api/auth/callback"},
            {"github_oauth_redirect_uri": "https://0.0.0.0:8000/api/auth/callback"},
            {"github_oauth_redirect_uri": "https://api.prsentinel.example/wrong/path"},
            {"github_oauth_redirect_uri": "https://api.prsentinel.example/extra/api/auth/callback"},
            {"session_cookie_secure": False},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                prod = _valid_prod_settings(**overrides)
                with self.assertRaises(ValueError):
                    validate_production_settings(prod)


class TestProductionDeploymentSmoke(unittest.TestCase):
    def test_liveness_and_readiness_with_working_redis_store(self) -> None:
        fake_redis = MagicMock(spec=RedisSecurityStore)
        fake_redis.ping.return_value = True
        prod = _valid_prod_settings()
        with patch("app.main.settings", prod):
            app = create_app(security_store=fake_redis)
            with TestClient(app) as client:
                health = client.get("/api/health")
                self.assertEqual(health.status_code, 200)
                self.assertEqual(health.json()["status"], "ok")
                self.assertEqual(
                    health.headers.get("Strict-Transport-Security"),
                    "max-age=31536000; includeSubDomains",
                )
                self.assertEqual(health.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(health.headers.get("X-Frame-Options"), "DENY")
                self.assertEqual(health.headers.get("Referrer-Policy"), "no-referrer")
                self.assertEqual(health.headers.get("Cache-Control"), "no-store")

                ready = client.get("/api/ready")
                self.assertEqual(ready.status_code, 200)
                self.assertEqual(ready.json(), {"status": "ready", "store": "redis"})
        # Externally injected store must NOT be closed on app shutdown.
        fake_redis.close.assert_not_called()

    def test_readiness_failure_does_not_leak_internal_details(self) -> None:
        fake_redis = MagicMock(spec=RedisSecurityStore)
        fake_redis.ping.side_effect = RuntimeError(
            "Unable to connect to redis://secret-user:secret-pass@internal-host:6379/0"
        )
        prod = _valid_prod_settings()
        with patch("app.main.settings", prod):
            app = create_app(security_store=fake_redis)
            resp = TestClient(app).get("/api/ready")
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json(), {"status": "unavailable", "store": "redis"})
        self.assertNotIn("secret-pass", resp.text)
        self.assertNotIn("internal-host", resp.text)

    def test_redis_unavailable_fails_production_startup_lifespan(self) -> None:
        fake_redis = MagicMock(spec=RedisSecurityStore)
        fake_redis.ping.side_effect = RuntimeError(
            "Unable to connect to the configured Redis service."
        )
        prod = _valid_prod_settings(redis_url="rediss://redis.prsentinel.example:6380/0")
        with patch("app.main.settings", prod), patch(
            "app.main.resolve_security_store",
            return_value=(fake_redis, True),
        ):
            app = create_app()
            with self.assertRaises(RuntimeError):
                with TestClient(app):
                    pass

    def test_create_app_rejects_invalid_production_config(self) -> None:
        bad_prod = _valid_prod_settings(
            github_oauth_client_secret=None,
        )
        with patch("app.main.settings", bad_prod):
            with self.assertRaises(ValueError):
                create_app(security_store=_FakeSharedStore())

    def test_production_cors_allows_trusted_origin_and_blocks_untrusted(self) -> None:
        prod = _valid_prod_settings()
        with patch("app.main.settings", prod):
            app = create_app(security_store=_FakeSharedStore())
            client = TestClient(app)

            preflight = client.options(
                "/api/review/file",
                headers={
                    "Origin": "https://app.prsentinel.example",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
                },
            )
            self.assertEqual(preflight.status_code, 200)
            self.assertEqual(
                preflight.headers.get("access-control-allow-origin"),
                "https://app.prsentinel.example",
            )
            self.assertEqual(
                preflight.headers.get("access-control-allow-credentials"),
                "true",
            )
            self.assertIn(
                "x-csrf-token",
                (preflight.headers.get("access-control-allow-headers") or "").lower(),
            )

            trusted_get = client.get(
                "/api/health",
                headers={"Origin": "https://app.prsentinel.example"},
            )
            self.assertEqual(
                trusted_get.headers.get("access-control-allow-origin"),
                "https://app.prsentinel.example",
            )
            exposed = (
                trusted_get.headers.get("access-control-expose-headers") or ""
            ).lower()
            self.assertIn("retry-after", exposed)
            self.assertIn("x-error-code", exposed)

            untrusted_get = client.get(
                "/api/health",
                headers={"Origin": "https://evil.example"},
            )
            self.assertIsNone(untrusted_get.headers.get("access-control-allow-origin"))

    def test_production_oauth_login_cookie_is_secure_httponly_samesite_lax(self) -> None:
        prod_mem = _valid_prod_settings(allow_in_memory_store_in_production=True)
        store = InMemorySecurityStore()
        with patch("app.main.settings", prod_mem), patch(
            "app.api.routes.auth.settings", prod_mem
        ), patch("app.services.auth_service.settings", prod_mem):
            app = create_app(security_store=store)
            client = TestClient(app)
            resp = client.get("/api/auth/login", follow_redirects=False)

        self.assertEqual(resp.status_code, 302)
        location = resp.headers.get("location", "")
        self.assertTrue(location.startswith("https://github.com/login/oauth/authorize?"))
        self.assertIn("code_challenge_method=S256", location)
        set_cookie = resp.headers.get("set-cookie", "")
        cookie = SimpleCookie()
        cookie.load(set_cookie)
        morsel = cookie["pr_sentinel_oauth_state"]
        self.assertTrue(bool(morsel["secure"]))
        self.assertTrue(bool(morsel["httponly"]))
        self.assertEqual(morsel["samesite"].lower(), "lax")
        self.assertEqual(morsel["path"], "/api/auth/callback")


if __name__ == "__main__":
    unittest.main()

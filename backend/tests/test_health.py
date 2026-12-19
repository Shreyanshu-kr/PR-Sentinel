import unittest
from datetime import datetime

from app.api.routes.health import health_check
from app.core.config import settings
from app.main import app


class TestHealthSetup(unittest.TestCase):
    def test_app_registers_expected_routes(self) -> None:
        paths = set(app.openapi()["paths"].keys())
        self.assertIn("/", paths)
        self.assertIn("/api/health", paths)

    def test_health_check_payload(self) -> None:
        payload = health_check()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["service"], settings.app_name)
        self.assertEqual(payload["version"], settings.app_version)
        self.assertEqual(payload["environment"], settings.environment)
        # Verify timestamp is a valid ISO-8601 string
        parsed = datetime.fromisoformat(payload["timestamp"])
        self.assertIsNotNone(parsed.tzinfo)

    def test_cors_origins_configured(self) -> None:
        self.assertIn("http://localhost:5173", settings.cors_origins)
        self.assertIn("http://127.0.0.1:5173", settings.cors_origins)


if __name__ == "__main__":
    unittest.main()

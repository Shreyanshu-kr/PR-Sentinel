import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.schemas.github import (
    FileContentResponse,
    RepositoryInfo,
    RepositoryTreeResponse,
    TreeItem,
)
from app.schemas.repository_review import RepositoryReviewRequest
from app.schemas.review import (
    FileReviewResponse,
    ReviewFinding,
    ScannerToolResult,
    StaticAnalysisSummary,
)
from app.services.ai_provider import AIProviderTimeoutError
from app.services.github_service import RepositoryNotFoundError
from app.services.repository_file_selector import (
    is_secret_or_credential_path,
    select_repository_files,
)
from app.services.repository_review_service import review_repository


def _sample_repo() -> RepositoryInfo:
    return RepositoryInfo(
        name="demo",
        owner="acme",
        full_name="acme/demo",
        description="Demo repo",
        stars=12,
        forks=3,
        language="Python",
        default_branch="main",
        html_url="https://github.com/acme/demo",
        updated_at="2026-12-20T00:00:00Z",
        visibility="public",
        is_private=False,
    )


class TestRepositoryFileSelection(unittest.TestCase):
    def test_secret_and_credential_files_detected(self) -> None:
        secret_paths = [
            ".env",
            "backend/.env",
            ".env.local",
            ".env.production",
            "certs/server.key",
            "certs/ca.pem",
            "id_rsa",
            "config/credentials.json",
            "secrets.py",
            "app_secret.yaml",
        ]
        for path in secret_paths:
            with self.subTest(path=path):
                self.assertTrue(is_secret_or_credential_path(path))

    def test_filters_excluded_dirs_secrets_generated_and_enforces_limits(self) -> None:
        items = [
            TreeItem(path=".env", name=".env", type="blob", size=100),
            TreeItem(path="certs/private.pem", name="private.pem", type="blob", size=100),
            TreeItem(path="node_modules/pkg/index.js", name="index.js", type="blob", size=100),
            TreeItem(path="vendor/lib.py", name="lib.py", type="blob", size=100),
            TreeItem(path="public/app.min.js", name="app.min.js", type="blob", size=100),
            TreeItem(path="package-lock.json", name="package-lock.json", type="blob", size=500),
            TreeItem(path="README.md", name="README.md", type="blob", size=100),
            TreeItem(path="huge.py", name="huge.py", type="blob", size=50_000),
            TreeItem(path="src/a.py", name="a.py", type="blob", size=600),
            TreeItem(path="src/b.py", name="b.py", type="blob", size=600),
            TreeItem(path="src/c.py", name="c.py", type="blob", size=600),
        ]

        eligible, skipped = select_repository_files(
            items,
            max_files=2,
            max_file_bytes=10_000,
            max_total_bytes=1_000,
        )
        # Only src/a.py fits within max_total_bytes=1000
        self.assertEqual([i.path for i in eligible], ["src/a.py"])
        reasons_by_path = {s.path: s.reason for s in skipped}
        self.assertIn("security-sensitive", reasons_by_path[".env"])
        self.assertIn("security-sensitive", reasons_by_path["certs/private.pem"])
        self.assertIn("Excluded directory", reasons_by_path["node_modules/pkg/index.js"])
        self.assertIn("Excluded directory", reasons_by_path["vendor/lib.py"])
        self.assertIn("minified, generated", reasons_by_path["public/app.min.js"])
        self.assertIn("individual size limit", reasons_by_path["huge.py"])
        self.assertIn("total source-size limit", reasons_by_path["src/b.py"])


class TestRepositoryReviewOrchestration(unittest.TestCase):
    def test_aggregates_findings_deduplicates_and_handles_partial_failure(self) -> None:
        repo = _sample_repo()
        tree = RepositoryTreeResponse(
            owner="acme",
            repo="demo",
            default_branch="main",
            truncated=True,
            limit_reached=False,
            total_items=4,
            ignored_items=0,
            items=[
                TreeItem(path=".env", name=".env", type="blob", size=50),
                TreeItem(path="src/app.py", name="app.py", type="blob", size=100),
                TreeItem(path="src/slow.py", name="slow.py", type="blob", size=100),
                TreeItem(path="src/util.js", name="util.js", type="blob", size=80),
            ],
        )

        files = {
            "src/app.py": FileContentResponse(
                owner="acme",
                repo="demo",
                branch="main",
                path="src/app.py",
                name="app.py",
                size=100,
                language="python",
                encoding="utf-8",
                is_binary=False,
                content="import os\nos.system(cmd)\n",
            ),
            "src/slow.py": FileContentResponse(
                owner="acme",
                repo="demo",
                branch="main",
                path="src/slow.py",
                name="slow.py",
                size=100,
                language="python",
                encoding="utf-8",
                is_binary=False,
                content="x = 1\n",
            ),
            "src/util.js": FileContentResponse(
                owner="acme",
                repo="demo",
                branch="main",
                path="src/util.js",
                name="util.js",
                size=80,
                language="javascript",
                encoding="utf-8",
                is_binary=False,
                content="el.innerHTML = data;\n",
            ),
        }

        def fake_reviewer(file_req):
            if file_req.file_path == "src/slow.py":
                raise AIProviderTimeoutError("Gemini timed out")
            if file_req.file_path == "src/app.py":
                bandit_finding = ReviewFinding(
                    title="Bandit B605: shell",
                    description="Shell call.",
                    severity="high",
                    confidence="high",
                    category="security",
                    file_path="src/app.py",
                    line_number=2,
                    evidence="os.system(cmd)",
                    suggestion="Use subprocess.run with shell=False.",
                    source="bandit",
                )
                gemini_finding = ReviewFinding(
                    title="Potential command injection",
                    description="Untrusted input reaches shell.",
                    severity="high",
                    confidence="high",
                    category="security",
                    file_path="src/app.py",
                    line_number=2,
                    evidence="os.system(cmd)",
                    suggestion="Avoid os.system.",
                    source="gemini",
                )
                return FileReviewResponse(
                    summary="Command injection found.",
                    overall_status="needs_attention",
                    findings=[bandit_finding, bandit_finding, gemini_finding],
                    static_analysis=StaticAnalysisSummary(
                        status="completed",
                        tools=[
                            ScannerToolResult(name="bandit", status="completed", findings_count=1),
                            ScannerToolResult(name="semgrep", status="completed", findings_count=0),
                        ],
                    ),
                )
            return FileReviewResponse(
                summary="XSS risk.",
                overall_status="needs_attention",
                findings=[
                    ReviewFinding(
                        title="Semgrep: innerHTML XSS",
                        description="Direct innerHTML assignment.",
                        severity="medium",
                        confidence="medium",
                        category="security",
                        file_path="src/util.js",
                        line_number=1,
                        evidence="el.innerHTML = data;",
                        suggestion="Use textContent.",
                        source="semgrep",
                    )
                ],
                static_analysis=StaticAnalysisSummary(
                    status="completed",
                    tools=[
                        ScannerToolResult(name="bandit", status="skipped", findings_count=0),
                        ScannerToolResult(name="semgrep", status="completed", findings_count=1),
                    ],
                ),
            )

        response = review_repository(
            RepositoryReviewRequest(url="https://github.com/acme/demo"),
            repo_info_fetcher=lambda _o, _r: repo,
            repo_tree_fetcher=lambda _o, _r, _b: tree,
            file_fetcher=lambda _o, _r, p, _b: files[p],
            file_reviewer=fake_reviewer,
        )

        self.assertEqual(response.overall_status, "partial")
        self.assertEqual(response.total_discovered_files, 4)
        self.assertEqual(response.total_analyzed_files, 2)
        # Bandit duplicate removed while preserving Bandit + Gemini + Semgrep
        self.assertEqual(response.total_findings, 3)
        self.assertEqual(response.severity_counts.high, 2)
        self.assertEqual(response.severity_counts.medium, 1)
        self.assertEqual(response.category_counts.security, 3)
        self.assertEqual(response.findings_by_file[0].file_path, "src/app.py")
        self.assertEqual(response.findings_by_file[0].findings_count, 2)
        self.assertEqual(len(response.skipped_files), 1)
        self.assertEqual(response.skipped_files[0].path, ".env")
        self.assertTrue(any("truncated" in w.lower() for w in response.warnings))
        self.assertTrue(any("src/slow.py" in w for w in response.warnings))
        self.assertEqual(response.static_analysis.status, "completed")


class TestRepositoryReviewRoute(unittest.TestCase):
    def setUp(self) -> None:
        import time
        from app.core.config import settings as app_settings
        from app.main import create_app
        from app.security.in_memory_store import InMemorySecurityStore
        from app.security.store import SessionRecord

        self.store = InMemorySecurityStore()
        now = time.time()
        self.session = SessionRecord(
            session_id="test-repo-review-session",
            user_id="2",
            username="reviewer",
            avatar_url=None,
            csrf_token="test-repo-review-csrf",
            created_at=now,
            expires_at=now + 3600,
        )
        self.store.create_session(self.session, ttl_seconds=3600)
        self.app = create_app(security_store=self.store)
        self.client = TestClient(self.app)
        self.client.cookies.set(app_settings.session_cookie_name, self.session.session_id)
        self.client.headers.update(
            {
                "Origin": "http://localhost:5173",
                "X-CSRF-Token": self.session.csrf_token,
            }
        )

    def test_route_registered(self) -> None:
        paths = set(app.openapi()["paths"].keys())
        self.assertIn("/api/review/repository", paths)

    def test_invalid_url_returns_400(self) -> None:
        resp = self.client.post(
            "/api/review/repository",
            json={"url": "https://gitlab.com/acme/demo"},
        )
        self.assertEqual(resp.status_code, 400)

    @patch("app.api.routes.review.review_repository")
    def test_missing_repository_returns_404(self, mock_review) -> None:
        mock_review.side_effect = RepositoryNotFoundError("Repository not found.")
        resp = self.client.post(
            "/api/review/repository",
            json={"url": "https://github.com/acme/missing"},
        )
        self.assertEqual(resp.status_code, 404)

    @patch("app.api.routes.review.review_repository")
    def test_valid_repository_route_returns_200(self, mock_review) -> None:
        mock_review.return_value = {
            "repository": _sample_repo().model_dump(),
            "branch": "main",
            "overall_status": "passed",
            "summary": "No issues found.",
            "total_discovered_files": 2,
            "total_analyzed_files": 2,
            "total_findings": 0,
            "severity_counts": {"critical": 0, "high": 0, "medium": 0, "low": 0},
            "category_counts": {"bug": 0, "security": 0, "performance": 0, "code_quality": 0},
            "findings": [],
            "findings_by_file": [],
            "skipped_files": [],
            "warnings": [],
            "static_analysis": {"status": "completed", "tools": []},
        }
        resp = self.client.post(
            "/api/review/repository",
            json={"url": "https://github.com/acme/demo"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["overall_status"], "passed")


if __name__ == "__main__":
    unittest.main()

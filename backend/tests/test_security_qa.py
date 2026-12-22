import unittest

from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.github import RepositoryInfo, RepositoryTreeResponse, TreeItem
from app.schemas.repository_review import RepositoryReviewRequest
from app.services.repository_file_selector import is_secret_or_credential_path
from app.services.repository_review_service import review_repository


class TestSecurityHeadersAndErrorHandling(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def test_security_headers_present_on_api_routes(self) -> None:
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(resp.headers.get("x-frame-options"), "DENY")
        self.assertEqual(resp.headers.get("referrer-policy"), "no-referrer")
        self.assertEqual(resp.headers.get("cache-control"), "no-store")

    def test_cors_rejects_untrusted_origin(self) -> None:
        resp = self.client.get(
            "/api/health",
            headers={"Origin": "https://evil.example.com"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.headers.get("access-control-allow-origin"))

    def test_unhandled_exception_does_not_leak_traceback_or_secrets(self) -> None:
        @self.app.get("/api/_test_boom")
        def boom():
            raise RuntimeError("secret-token-value-12345")

        resp = self.client.get("/api/_test_boom")
        self.assertEqual(resp.status_code, 500)
        self.assertEqual(
            resp.json(),
            {"detail": "An unexpected internal server error occurred."},
        )
        self.assertNotIn("secret-token-value-12345", resp.text)
        self.assertNotIn("Traceback", resp.text)


class TestCloudSecretExclusionsAndEmptyRepo(unittest.TestCase):
    def test_cloud_ssh_and_terraform_secret_paths_excluded(self) -> None:
        paths = [
            ".aws/credentials",
            ".ssh/id_ed25519",
            ".gcp/key.json",
            "infra/terraform.tfvars",
            "infra/prod.tfstate",
            "infra/prod.tfstate.backup",
            "k8s/kubeconfig",
            "config/service_account.json",
            "certs/client.ppk",
            "network/corp.ovpn",
        ]
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue(is_secret_or_credential_path(path))

    def test_repository_with_only_excluded_files_never_fetches_content(self) -> None:
        repo = RepositoryInfo(
            name="secrets-only",
            owner="acme",
            full_name="acme/secrets-only",
            description="Only excluded files.",
            stars=0,
            forks=0,
            language=None,
            default_branch="main",
            html_url="https://github.com/acme/secrets-only",
            updated_at="2026-12-20T00:00:00Z",
            visibility="public",
            is_private=False,
        )
        tree = RepositoryTreeResponse(
            owner="acme",
            repo="secrets-only",
            default_branch="main",
            truncated=False,
            limit_reached=False,
            total_items=3,
            ignored_items=0,
            items=[
                TreeItem(path=".env", name=".env", type="blob", size=50),
                TreeItem(path=".aws/credentials", name="credentials", type="blob", size=80),
                TreeItem(path="README.md", name="README.md", type="blob", size=200),
            ],
        )

        def fail_if_called(*_args, **_kwargs):
            raise AssertionError("Secret or excluded file must never be fetched!")

        result = review_repository(
            RepositoryReviewRequest(url="https://github.com/acme/secrets-only"),
            repo_info_fetcher=lambda _o, _r: repo,
            repo_tree_fetcher=lambda _o, _r, _b: tree,
            file_fetcher=fail_if_called,
            file_reviewer=fail_if_called,
        )
        self.assertEqual(result.total_analyzed_files, 0)
        self.assertEqual(result.total_findings, 0)
        self.assertEqual(len(result.skipped_files), 3)
        self.assertEqual(result.overall_status, "passed")


if __name__ == "__main__":
    unittest.main()

import base64
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.github_service import (
    FileTooLargeError,
    GitHubRateLimitError,
    GitHubTimeoutError,
    InvalidFilePathError,
    InvalidGitHubUrlError,
    RepositoryNotFoundError,
    fetch_file_content,
    fetch_repository_info,
    fetch_repository_tree,
    parse_github_url,
    validate_file_path,
)


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


class TestGitHubValidation(unittest.TestCase):
    def test_valid_github_urls(self) -> None:
        self.assertEqual(
            parse_github_url("https://github.com/fastapi/fastapi"),
            ("fastapi", "fastapi"),
        )
        self.assertEqual(
            parse_github_url("https://github.com/tiangolo/fastapi/"),
            ("tiangolo", "fastapi"),
        )
        self.assertEqual(
            parse_github_url("https://github.com/pallets/flask.git"),
            ("pallets", "flask"),
        )
        self.assertEqual(
            parse_github_url("https://www.github.com/facebook/react"),
            ("facebook", "react"),
        )

    def test_invalid_github_urls(self) -> None:
        invalid_urls = [
            "",
            "   ",
            "http://github.com/fastapi/fastapi",
            "https://gitlab.com/owner/repo",
            "git@github.com:owner/repo.git",
            "https://github.com/only-owner",
            "https://github.com/owner/repo/issues",
            "https://github.com/owner/repo?tab=readme",
            "https://github.com/owner/repo#section",
            "https://github.com/-bad-owner/repo",
            "https://github.com/owner/bad..repo",
            "https://github.com/owner/repo with-space",
        ]
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertRaises(InvalidGitHubUrlError):
                    parse_github_url(url)

    def test_valid_file_paths(self) -> None:
        self.assertEqual(validate_file_path("README.md"), "README.md")
        self.assertEqual(validate_file_path("src/app/main.py"), "src/app/main.py")
        self.assertEqual(
            validate_file_path("frontend/src/App.tsx"),
            "frontend/src/App.tsx",
        )

    def test_invalid_and_traversal_file_paths(self) -> None:
        invalid_paths = [
            "",
            "   ",
            "../secret.txt",
            "src/../../etc/passwd",
            "%2e%2e%2fsecret.txt",
            "/etc/passwd",
            "src\\app\\main.py",
            "C:/Windows/System32/drivers/etc/hosts",
            "src/./main.py",
            "src//main.py",
            "src/bad\x00.py",
        ]
        for path in invalid_paths:
            with self.subTest(path=path):
                with self.assertRaises(InvalidFilePathError):
                    validate_file_path(path)


class TestGitHubService(unittest.TestCase):
    def test_fetch_repository_info_success(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/repos/pallets/flask")
            return httpx.Response(
                200,
                json={
                    "name": "flask",
                    "owner": {"login": "pallets"},
                    "full_name": "pallets/flask",
                    "description": "The Python micro framework.",
                    "stargazers_count": 69000,
                    "forks_count": 16000,
                    "language": "Python",
                    "default_branch": "main",
                    "html_url": "https://github.com/pallets/flask",
                    "updated_at": "2026-12-01T12:00:00Z",
                    "visibility": "public",
                    "private": False,
                },
            )

        with _mock_client(handler) as client:
            info = fetch_repository_info("pallets", "flask", client=client)

        self.assertEqual(info.owner, "pallets")
        self.assertEqual(info.name, "flask")
        self.assertEqual(info.stars, 69000)
        self.assertEqual(info.forks, 16000)
        self.assertEqual(info.language, "Python")
        self.assertEqual(info.default_branch, "main")
        self.assertEqual(info.visibility, "public")
        self.assertFalse(info.is_private)

    def test_fetch_repository_not_found(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"message": "Not Found"})

        with _mock_client(handler) as client:
            with self.assertRaises(RepositoryNotFoundError):
                fetch_repository_info("nope", "missing", client=client)

    def test_fetch_repository_rate_limit(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                403,
                headers={"x-ratelimit-remaining": "0", "retry-after": "60"},
                json={"message": "API rate limit exceeded"},
            )

        with _mock_client(handler) as client:
            with self.assertRaises(GitHubRateLimitError) as ctx:
                fetch_repository_info("pallets", "flask", client=client)
        self.assertIn("60", str(ctx.exception))

    def test_fetch_repository_timeout(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out", request=request)

        with _mock_client(handler) as client:
            with self.assertRaises(GitHubTimeoutError):
                fetch_repository_info("pallets", "flask", client=client)

    def test_fetch_repository_tree_filters_ignored_and_handles_truncated(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/repos/acme/demo/git/trees/main")
            return httpx.Response(
                200,
                json={
                    "truncated": True,
                    "tree": [
                        {"path": ".git/config", "type": "blob", "size": 120},
                        {"path": "node_modules/pkg/index.js", "type": "blob", "size": 500},
                        {"path": "dist/bundle.js", "type": "blob", "size": 1200},
                        {"path": "src", "type": "tree"},
                        {"path": "src/main.py", "type": "blob", "size": 42},
                        {"path": "README.md", "type": "blob", "size": 100},
                    ],
                },
            )

        with _mock_client(handler) as client:
            tree = fetch_repository_tree("acme", "demo", branch="main", client=client)

        self.assertTrue(tree.truncated)
        self.assertEqual(tree.total_items, 6)
        self.assertEqual(tree.ignored_items, 3)
        paths = [item.path for item in tree.items]
        self.assertEqual(paths, ["src", "README.md", "src/main.py"])

    def test_fetch_file_content_success(self) -> None:
        sample_code = "def hello() -> str:\n    return 'hi'\n"
        encoded = base64.b64encode(sample_code.encode("utf-8")).decode("ascii")

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "name": "main.py",
                    "path": "src/main.py",
                    "size": len(sample_code),
                    "encoding": "base64",
                    "content": encoded,
                },
            )

        with _mock_client(handler) as client:
            result = fetch_file_content(
                "acme", "demo", path="src/main.py", branch="main", client=client
            )

        self.assertEqual(result.language, "python")
        self.assertFalse(result.is_binary)
        self.assertEqual(result.content, sample_code)

    def test_fetch_file_content_rejects_oversized_file(self) -> None:
        oversized = settings.github_max_file_bytes + 100

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "name": "huge.py",
                    "path": "huge.py",
                    "size": oversized,
                    "encoding": "base64",
                    "content": "",
                },
            )

        with _mock_client(handler) as client:
            with self.assertRaises(FileTooLargeError):
                fetch_file_content(
                    "acme", "demo", path="huge.py", branch="main", client=client
                )

    def test_fetch_file_content_detects_binary_even_with_py_extension(self) -> None:
        binary_bytes = b"\x00\x01\x02\xff\xfe"
        encoded = base64.b64encode(binary_bytes).decode("ascii")

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "name": "fake.py",
                    "path": "fake.py",
                    "size": len(binary_bytes),
                    "encoding": "base64",
                    "content": encoded,
                },
            )

        with _mock_client(handler) as client:
            result = fetch_file_content(
                "acme", "demo", path="fake.py", branch="main", client=client
            )

        self.assertTrue(result.is_binary)
        self.assertIsNone(result.content)
        self.assertIn("Binary", result.message or "")

    def test_fetch_file_content_rejects_directory_response(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=[{"name": "a.py"}])

        with _mock_client(handler) as client:
            with self.assertRaises(InvalidFilePathError):
                fetch_file_content(
                    "acme", "demo", path="src", branch="main", client=client
                )

    def test_fetch_flask_paths_with_multiline_base64(self) -> None:
        cases = [
            ("src/flask/__init__.py", "python", "from .app import Flask as Flask\n" * 4),
            ("src/flask/app.py", "python", "class Flask:\n    pass\n" * 5),
            ("README.md", "markdown", "# Flask\n\nA Python micro web framework.\n" * 3),
        ]
        for file_path, expected_lang, content in cases:
            raw_b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
            # Simulate GitHub Contents API wrapping base64 lines at 60 chars with '\n'
            wrapped_b64 = "\n".join(
                raw_b64[i : i + 60] for i in range(0, len(raw_b64), 60)
            ) + "\n"

            def handler(
                request: httpx.Request,
                expected_path: str = file_path,
                encoded: str = wrapped_b64,
                size: int = len(content.encode("utf-8")),
            ) -> httpx.Response:
                self.assertEqual(
                    request.url.path,
                    f"/repos/pallets/flask/contents/{expected_path}",
                )
                self.assertEqual(request.url.params.get("ref"), "main")
                return httpx.Response(
                    200,
                    json={
                        "type": "file",
                        "name": expected_path.split("/")[-1],
                        "path": expected_path,
                        "size": size,
                        "encoding": "base64",
                        "content": encoded,
                    },
                )

            with self.subTest(path=file_path):
                with _mock_client(handler) as client:
                    result = fetch_file_content(
                        "pallets",
                        "flask",
                        path=file_path,
                        branch="main",
                        client=client,
                    )
                self.assertEqual(result.path, file_path)
                self.assertEqual(result.language, expected_lang)
                self.assertFalse(result.is_binary)
                self.assertEqual(result.content, content)


class TestGitHubRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_routes_registered(self) -> None:
        paths = set(app.openapi()["paths"].keys())
        self.assertIn("/api/github/repository", paths)
        self.assertIn("/api/github/tree", paths)
        self.assertIn("/api/github/file", paths)

    def test_repository_route_invalid_url_returns_400(self) -> None:
        resp = self.client.get(
            "/api/github/repository",
            params={"url": "https://gitlab.com/foo/bar"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_file_route_traversal_returns_400(self) -> None:
        resp = self.client.get(
            "/api/github/file",
            params={
                "url": "https://github.com/acme/demo",
                "path": "../secret.env",
            },
        )
        self.assertEqual(resp.status_code, 400)

    @patch("app.api.routes.github.fetch_repository_info")
    def test_repository_route_success(self, mock_fetch) -> None:
        mock_fetch.return_value = {
            "name": "demo",
            "owner": "acme",
            "full_name": "acme/demo",
            "description": "Demo repo",
            "stars": 10,
            "forks": 2,
            "language": "TypeScript",
            "default_branch": "main",
            "html_url": "https://github.com/acme/demo",
            "updated_at": "2026-12-01T00:00:00Z",
            "visibility": "public",
            "is_private": False,
        }
        resp = self.client.get(
            "/api/github/repository",
            params={"url": "https://github.com/acme/demo"},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["full_name"], "acme/demo")
        self.assertEqual(body["stars"], 10)
        mock_fetch.assert_called_once_with("acme", "demo")

    @patch("app.api.routes.github.fetch_file_content")
    def test_file_route_oversized_returns_413(self, mock_fetch) -> None:
        mock_fetch.side_effect = FileTooLargeError("too large")
        resp = self.client.get(
            "/api/github/file",
            params={
                "owner": "acme",
                "repo": "demo",
                "path": "big.js",
            },
        )
        self.assertEqual(resp.status_code, 413)


if __name__ == "__main__":
    unittest.main()

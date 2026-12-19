import base64
import binascii
import posixpath
import re
from pathlib import PurePosixPath
from typing import Any, Optional
from urllib.parse import quote, unquote, urlparse

import httpx

from app.core.config import settings
from app.schemas.github import (
    FileContentResponse,
    RepositoryInfo,
    RepositoryTreeResponse,
    TreeItem,
)

# GitHub username/org rule: 1-39 chars, alphanumeric or hyphen, no leading/trailing hyphen
_OWNER_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
# GitHub repository name rule: letters, digits, dot, underscore, hyphen (1-100 chars)
_REPO_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9._/\-]{1,200}$")

# Folders/artifacts excluded from the file tree to keep the explorer clean
IGNORED_PATH_SEGMENTS = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "out",
        "target",
        "coverage",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".cache",
        ".idea",
        ".vscode",
    }
)

# Common language mapping for display hints (never used alone to trust safety)
EXTENSION_LANGUAGE_MAP: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".go": "go",
    ".rs": "rust",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".kt": "kotlin",
    ".swift": "swift",
    ".sql": "sql",
    ".sh": "bash",
    ".bash": "bash",
    ".ps1": "powershell",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".ini": "ini",
    ".cfg": "ini",
    ".xml": "xml",
    ".html": "html",
    ".css": "css",
    ".scss": "scss",
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".gitignore": "text",
    ".env.example": "text",
}

SPECIAL_FILENAME_LANGUAGE_MAP: dict[str, str] = {
    "dockerfile": "dockerfile",
    "makefile": "makefile",
    "license": "text",
    "readme": "markdown",
}


class GitHubServiceError(Exception):
    """Base error for GitHub integration failures."""


class InvalidGitHubUrlError(GitHubServiceError):
    """Raised when a GitHub URL or owner/repo pair is invalid."""


class InvalidFilePathError(GitHubServiceError):
    """Raised when a requested repository file path is unsafe or invalid."""


class RepositoryNotFoundError(GitHubServiceError):
    """Raised when the target repository does not exist or is inaccessible."""


class ResourceNotFoundError(GitHubServiceError):
    """Raised when a requested branch or file does not exist."""


class FileTooLargeError(GitHubServiceError):
    """Raised when a file exceeds the configured maximum size."""


class GitHubRateLimitError(GitHubServiceError):
    """Raised when GitHub API rate limit is exceeded."""


class GitHubTimeoutError(GitHubServiceError):
    """Raised when a GitHub API request times out."""


def validate_owner_repo(owner: str, repo: str) -> tuple[str, str]:
    """Validate GitHub owner and repository names."""
    clean_owner = owner.strip()
    clean_repo = repo.strip()

    if clean_repo.endswith(".git"):
        clean_repo = clean_repo[:-4]

    if not clean_owner or not _OWNER_PATTERN.fullmatch(clean_owner):
        raise InvalidGitHubUrlError(
            "Invalid GitHub owner name. Use letters, numbers, or single hyphens (1-39 characters)."
        )

    if (
        not clean_repo
        or clean_repo in {".", ".."}
        or ".." in clean_repo
        or not _REPO_PATTERN.fullmatch(clean_repo)
    ):
        raise InvalidGitHubUrlError(
            "Invalid GitHub repository name. Use letters, numbers, '.', '_', or '-'."
        )

    return clean_owner, clean_repo


def parse_github_url(raw_url: str) -> tuple[str, str]:
    """Parse and strictly validate a standard HTTPS GitHub repository URL."""
    url = raw_url.strip()
    if not url:
        raise InvalidGitHubUrlError("GitHub repository URL is required.")

    if any(ch.isspace() for ch in url):
        raise InvalidGitHubUrlError("GitHub URL must not contain whitespace.")

    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise InvalidGitHubUrlError(
            "Only HTTPS GitHub repository URLs are supported (e.g. https://github.com/owner/repo)."
        )

    if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        raise InvalidGitHubUrlError(
            "URL must point to github.com (e.g. https://github.com/owner/repo)."
        )

    if parsed.query or parsed.fragment or parsed.params:
        raise InvalidGitHubUrlError(
            "Repository URL must not include query parameters or fragments."
        )

    path_parts = [part for part in parsed.path.split("/") if part]
    if len(path_parts) != 2:
        raise InvalidGitHubUrlError(
            "Expected a repository URL with format https://github.com/<owner>/<repository>."
        )

    return validate_owner_repo(path_parts[0], path_parts[1])


def resolve_repo_target(
    url: Optional[str] = None,
    owner: Optional[str] = None,
    repo: Optional[str] = None,
) -> tuple[str, str]:
    """Resolve repository owner/name from either a URL or explicit parameters."""
    if url is not None and url.strip():
        return parse_github_url(url)
    if owner is not None and repo is not None:
        return validate_owner_repo(owner, repo)
    raise InvalidGitHubUrlError(
        "Provide either a GitHub repository 'url' or both 'owner' and 'repo'."
    )


def validate_branch_name(branch: Optional[str]) -> Optional[str]:
    """Validate an optional git branch name."""
    if branch is None:
        return None
    clean = branch.strip()
    if not clean:
        return None
    if (
        clean.startswith("/")
        or clean.endswith("/")
        or ".." in clean
        or "\\" in clean
        or not _BRANCH_PATTERN.fullmatch(clean)
    ):
        raise InvalidGitHubUrlError("Invalid branch name.")
    return clean


def validate_file_path(raw_path: str) -> str:
    """Validate a repository-relative POSIX file path and block path traversal."""
    if not raw_path or not raw_path.strip():
        raise InvalidFilePathError("File path is required.")

    # Reject URL-encoded traversal tricks (e.g., %2e%2e%2f)
    decoded = unquote(raw_path)
    for candidate in (raw_path, decoded):
        if "\x00" in candidate:
            raise InvalidFilePathError("File path contains invalid null byte.")
        if any(ord(ch) < 32 for ch in candidate):
            raise InvalidFilePathError("File path contains control characters.")
        if "\\" in candidate:
            raise InvalidFilePathError("Backslashes are not allowed in file paths.")
        if candidate.startswith("/"):
            raise InvalidFilePathError("Absolute file paths are not allowed.")
        if re.match(r"^[A-Za-z]:", candidate):
            raise InvalidFilePathError("Drive-qualified paths are not allowed.")

        parts = candidate.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise InvalidFilePathError(
                "Invalid file path. Path traversal and empty segments are not allowed."
            )

    normalized = posixpath.normpath(raw_path)
    if normalized.startswith(("/", "..")) or normalized == ".":
        raise InvalidFilePathError("Invalid normalized file path.")

    return normalized


def should_ignore_path(path: str) -> bool:
    """Return True if a path belongs to an ignored build/cache/dependency folder."""
    parts = PurePosixPath(path).parts
    return any(part in IGNORED_PATH_SEGMENTS for part in parts)


def detect_language(path: str) -> str:
    """Determine a display language label from the filename/extension."""
    posix_path = PurePosixPath(path)
    filename_lower = posix_path.name.lower()

    if filename_lower in SPECIAL_FILENAME_LANGUAGE_MAP:
        return SPECIAL_FILENAME_LANGUAGE_MAP[filename_lower]
    if filename_lower.endswith(".env.example"):
        return "text"

    return EXTENSION_LANGUAGE_MAP.get(posix_path.suffix.lower(), "text")


def is_likely_binary(raw_bytes: bytes) -> bool:
    """Check raw content bytes (not just extension) to detect binary files."""
    sample = raw_bytes[:8192]
    if b"\x00" in sample:
        return True
    try:
        raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _build_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "PR-Sentinel/0.2.0",
    }
    # Optional token for higher rate limits; never exposed or logged
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    return headers


def _handle_github_error_response(
    response: httpx.Response,
    resource_type: str = "repository",
) -> None:
    """Translate GitHub HTTP error responses into clear domain exceptions."""
    status = response.status_code

    if status == 404:
        if resource_type == "repository":
            raise RepositoryNotFoundError(
                "Repository not found. Make sure it exists and is public."
            )
        raise ResourceNotFoundError(f"Requested {resource_type} was not found.")

    if status == 429 or (
        status == 403
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "rate limit" in response.text.lower()
        )
    ):
        retry_after = response.headers.get("retry-after")
        if retry_after:
            raise GitHubRateLimitError(
                f"GitHub API rate limit exceeded. Please retry after {retry_after} seconds."
            )
        raise GitHubRateLimitError(
            "GitHub API rate limit exceeded. Please wait a bit before trying again."
        )

    if status == 403:
        raise RepositoryNotFoundError(
            "Access denied by GitHub. Private repositories are not supported in Phase 2."
        )

    raise GitHubServiceError(
        f"GitHub API returned an unexpected error (HTTP {status})."
    )


def _request_json(
    client: httpx.Client,
    endpoint: str,
    params: Optional[dict[str, str]] = None,
    resource_type: str = "repository",
) -> Any:
    url = f"{settings.github_api_base_url}{endpoint}"
    try:
        response = client.get(url, params=params, headers=_build_headers())
    except httpx.TimeoutException as exc:
        raise GitHubTimeoutError(
            "The request to GitHub timed out. Please try again."
        ) from exc
    except httpx.HTTPError as exc:
        raise GitHubServiceError(
            "Unable to communicate with GitHub API right now."
        ) from exc

    if response.status_code >= 400:
        _handle_github_error_response(response, resource_type=resource_type)

    try:
        return response.json()
    except ValueError as exc:
        raise GitHubServiceError("GitHub returned an invalid JSON response.") from exc


def fetch_repository_info(
    owner: str,
    repo: str,
    client: Optional[httpx.Client] = None,
) -> RepositoryInfo:
    """Fetch public repository metadata from GitHub REST API."""
    clean_owner, clean_repo = validate_owner_repo(owner, repo)
    own_client = client is None
    active_client = client or httpx.Client(
        timeout=settings.github_request_timeout,
        follow_redirects=True,
    )

    try:
        data = _request_json(
            active_client,
            f"/repos/{quote(clean_owner, safe='')}/{quote(clean_repo, safe='')}",
            resource_type="repository",
        )
    finally:
        if own_client:
            active_client.close()

    return RepositoryInfo(
        name=data["name"],
        owner=data["owner"]["login"],
        full_name=data["full_name"],
        description=data.get("description"),
        stars=int(data.get("stargazers_count", 0)),
        forks=int(data.get("forks_count", 0)),
        language=data.get("language"),
        default_branch=data.get("default_branch", "main"),
        html_url=data["html_url"],
        updated_at=data.get("updated_at"),
        visibility=data.get("visibility"),
        is_private=bool(data.get("private", False)),
    )


def fetch_repository_tree(
    owner: str,
    repo: str,
    branch: Optional[str] = None,
    client: Optional[httpx.Client] = None,
) -> RepositoryTreeResponse:
    """Fetch and filter the recursive file tree for a repository branch."""
    clean_owner, clean_repo = validate_owner_repo(owner, repo)
    clean_branch = validate_branch_name(branch)
    own_client = client is None
    active_client = client or httpx.Client(
        timeout=settings.github_request_timeout,
        follow_redirects=True,
    )

    try:
        target_branch = clean_branch
        if not target_branch:
            repo_info = fetch_repository_info(
                clean_owner, clean_repo, client=active_client
            )
            target_branch = repo_info.default_branch

        data = _request_json(
            active_client,
            f"/repos/{quote(clean_owner, safe='')}/{quote(clean_repo, safe='')}/git/trees/{quote(target_branch, safe='')}",
            params={"recursive": "1"},
            resource_type="branch or tree",
        )
    finally:
        if own_client:
            active_client.close()

    raw_tree = data.get("tree", [])
    truncated = bool(data.get("truncated", False))
    total_items = len(raw_tree)
    ignored_items = 0
    items: list[TreeItem] = []

    for entry in raw_tree:
        entry_type = entry.get("type")
        entry_path = entry.get("path", "")
        if entry_type not in {"blob", "tree"} or not entry_path:
            continue

        if should_ignore_path(entry_path):
            ignored_items += 1
            continue

        items.append(
            TreeItem(
                path=entry_path,
                name=PurePosixPath(entry_path).name,
                type=entry_type,
                size=entry.get("size") if entry_type == "blob" else None,
            )
        )

    limit_reached = len(items) > settings.github_max_tree_items
    if limit_reached:
        items = items[: settings.github_max_tree_items]

    # Sort directories first, then alphabetically by lowercase path
    items.sort(key=lambda item: (0 if item.type == "tree" else 1, item.path.lower()))

    return RepositoryTreeResponse(
        owner=clean_owner,
        repo=clean_repo,
        default_branch=target_branch,
        truncated=truncated,
        limit_reached=limit_reached,
        total_items=total_items,
        ignored_items=ignored_items,
        items=items,
    )


def fetch_file_content(
    owner: str,
    repo: str,
    path: str,
    branch: Optional[str] = None,
    client: Optional[httpx.Client] = None,
) -> FileContentResponse:
    """Fetch a single source file's content safely with size and binary checks."""
    clean_owner, clean_repo = validate_owner_repo(owner, repo)
    clean_path = validate_file_path(path)
    clean_branch = validate_branch_name(branch)
    own_client = client is None
    active_client = client or httpx.Client(
        timeout=settings.github_request_timeout,
        follow_redirects=True,
    )

    try:
        target_branch = clean_branch
        if not target_branch:
            repo_info = fetch_repository_info(
                clean_owner, clean_repo, client=active_client
            )
            target_branch = repo_info.default_branch

        encoded_path = "/".join(quote(part, safe="") for part in clean_path.split("/"))
        data = _request_json(
            active_client,
            f"/repos/{quote(clean_owner, safe='')}/{quote(clean_repo, safe='')}/contents/{encoded_path}",
            params={"ref": target_branch},
            resource_type="file",
        )
    finally:
        if own_client:
            active_client.close()

    if isinstance(data, list):
        raise InvalidFilePathError("The selected path is a directory, not a file.")

    item_type = data.get("type")
    if item_type != "file":
        raise InvalidFilePathError(
            f"Unsupported GitHub content type '{item_type}'. Only regular files can be displayed."
        )

    size = int(data.get("size", 0))
    if size > settings.github_max_file_bytes:
        raise FileTooLargeError(
            f"File is too large to preview ({size:,} bytes). "
            f"Maximum allowed size is {settings.github_max_file_bytes:,} bytes."
        )

    encoding = data.get("encoding", "")
    raw_content = data.get("content")
    name = data.get("name") or PurePosixPath(clean_path).name
    language = detect_language(clean_path)

    if encoding != "base64" or raw_content is None:
        return FileContentResponse(
            owner=clean_owner,
            repo=clean_repo,
            branch=target_branch,
            path=clean_path,
            name=name,
            size=size,
            language=language,
            encoding=encoding or "unknown",
            is_binary=True,
            content=None,
            message="This file encoding cannot be safely previewed as text.",
        )

    try:
        decoded_bytes = base64.b64decode(raw_content, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise GitHubServiceError("Failed to decode file content from GitHub.") from exc

    if len(decoded_bytes) > settings.github_max_file_bytes:
        raise FileTooLargeError(
            f"Decoded file exceeds the {settings.github_max_file_bytes:,}-byte limit."
        )

    if is_likely_binary(decoded_bytes):
        return FileContentResponse(
            owner=clean_owner,
            repo=clean_repo,
            branch=target_branch,
            path=clean_path,
            name=name,
            size=len(decoded_bytes),
            language=language,
            encoding="binary",
            is_binary=True,
            content=None,
            message="Binary or non-UTF-8 file detected. Preview is disabled for safety.",
        )

    text_content = decoded_bytes.decode("utf-8")
    return FileContentResponse(
        owner=clean_owner,
        repo=clean_repo,
        branch=target_branch,
        path=clean_path,
        name=name,
        size=len(decoded_bytes),
        language=language,
        encoding="utf-8",
        is_binary=False,
        content=text_content,
        message=None,
    )

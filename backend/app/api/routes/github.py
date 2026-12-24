from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.security.rate_limiter import enforce_github_rate_limit

from app.schemas.github import (
    FileContentResponse,
    RepositoryInfo,
    RepositoryTreeResponse,
)
from app.services.github_service import (
    FileTooLargeError,
    GitHubRateLimitError,
    GitHubServiceError,
    GitHubTimeoutError,
    InvalidFilePathError,
    InvalidGitHubUrlError,
    RepositoryNotFoundError,
    ResourceNotFoundError,
    fetch_file_content,
    fetch_repository_info,
    fetch_repository_tree,
    resolve_repo_target,
)

router = APIRouter(
    prefix="/github",
    tags=["GitHub"],
    dependencies=[Depends(enforce_github_rate_limit)],
)


def _raise_http_error(exc: GitHubServiceError) -> None:
    if isinstance(exc, (InvalidGitHubUrlError, InvalidFilePathError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, (RepositoryNotFoundError, ResourceNotFoundError)):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, FileTooLargeError):
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if isinstance(exc, GitHubRateLimitError):
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    if isinstance(exc, GitHubTimeoutError):
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/repository", response_model=RepositoryInfo)
def get_repository(
    url: Optional[str] = Query(
        default=None,
        description="HTTPS GitHub repository URL (e.g. https://github.com/owner/repo)",
    ),
    owner: Optional[str] = Query(default=None, description="GitHub owner or org"),
    repo: Optional[str] = Query(default=None, description="GitHub repository name"),
) -> RepositoryInfo:
    """Validate repository target and return public metadata from GitHub."""
    try:
        resolved_owner, resolved_repo = resolve_repo_target(url=url, owner=owner, repo=repo)
        return fetch_repository_info(resolved_owner, resolved_repo)
    except GitHubServiceError as exc:
        _raise_http_error(exc)
    raise AssertionError("unreachable")


@router.get("/tree", response_model=RepositoryTreeResponse)
def get_repository_tree(
    url: Optional[str] = Query(default=None, description="HTTPS GitHub repository URL"),
    owner: Optional[str] = Query(default=None, description="GitHub owner or org"),
    repo: Optional[str] = Query(default=None, description="GitHub repository name"),
    branch: Optional[str] = Query(
        default=None,
        description="Optional branch name (defaults to repository's default branch)",
    ),
) -> RepositoryTreeResponse:
    """Return a filtered recursive directory and file tree for a public repository."""
    try:
        resolved_owner, resolved_repo = resolve_repo_target(url=url, owner=owner, repo=repo)
        return fetch_repository_tree(resolved_owner, resolved_repo, branch=branch)
    except GitHubServiceError as exc:
        _raise_http_error(exc)
    raise AssertionError("unreachable")


@router.get("/file", response_model=FileContentResponse)
def get_repository_file(
    path: str = Query(..., description="Repository-relative POSIX file path"),
    url: Optional[str] = Query(default=None, description="HTTPS GitHub repository URL"),
    owner: Optional[str] = Query(default=None, description="GitHub owner or org"),
    repo: Optional[str] = Query(default=None, description="GitHub repository name"),
    branch: Optional[str] = Query(
        default=None,
        description="Optional branch name (defaults to repository's default branch)",
    ),
) -> FileContentResponse:
    """Retrieve a single source file safely with path, size, and binary checks."""
    try:
        resolved_owner, resolved_repo = resolve_repo_target(url=url, owner=owner, repo=repo)
        return fetch_file_content(
            resolved_owner,
            resolved_repo,
            path=path,
            branch=branch,
        )
    except GitHubServiceError as exc:
        _raise_http_error(exc)
    raise AssertionError("unreachable")

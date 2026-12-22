import re
from pathlib import PurePosixPath
from typing import Optional

from app.schemas.github import TreeItem
from app.schemas.repository_review import SkippedFile
from app.services.github_service import IGNORED_PATH_SEGMENTS

# Additional vendor/generated/build directories to exclude from repository review
_EXTRA_EXCLUDED_DIRS = frozenset(
    {
        "vendor",
        "third_party",
        "third-party",
        "bower_components",
        "generated",
        "gen",
        "migrations",
        "__snapshots__",
        ".terraform",
        ".gradle",
        "bin",
        "obj",
    }
)

_SUPPORTED_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".mts",
        ".cts",
        ".java",
        ".c",
        ".h",
        ".cpp",
        ".cc",
        ".cxx",
        ".hpp",
        ".hh",
        ".go",
        ".rs",
        ".rb",
        ".php",
        ".cs",
        ".html",
        ".htm",
        ".css",
        ".sql",
    }
)

_SECRET_EXTENSIONS = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".crt",
        ".cer",
        ".jks",
        ".keystore",
        ".kdbx",
        ".gpg",
        ".asc",
        ".ppk",
        ".ovpn",
        ".tfstate",
    }
)

_SECRET_DIRS = frozenset({".aws", ".ssh", ".gcp", ".gnupg"})

_SECRET_FILENAMES = frozenset(
    {
        ".env",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".htpasswd",
        ".dockercfg",
        "authorized_keys",
        "known_hosts",
        "kubeconfig",
        "terraform.tfvars",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "credentials.json",
        "service-account.json",
        "service_account.json",
        "gcloud-credentials.json",
        "secrets.json",
        "secrets.yaml",
        "secrets.yml",
        "secrets.toml",
        "secrets.env",
    }
)

_SECRET_NAME_PATTERN = re.compile(
    r"(?:^\.env(?:\.|$)|credential|secret|private[_-]?key|api[_-]?key|password|token)",
    re.IGNORECASE,
)

_GENERATED_OR_LOCK_FILENAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "pipfile.lock",
        "composer.lock",
        "cargo.lock",
        "go.sum",
    }
)


def is_secret_or_credential_path(path: str) -> bool:
    """Return True if the path looks like an environment, key, or credential file."""
    posix = PurePosixPath(path.replace("\\", "/"))
    name_lower = posix.name.lower()
    suffix_lower = posix.suffix.lower()

    if any(part.lower() in _SECRET_DIRS for part in posix.parts):
        return True
    if name_lower in _SECRET_FILENAMES or suffix_lower in _SECRET_EXTENSIONS:
        return True
    if ".tfstate." in name_lower or name_lower.endswith(".tfvars"):
        return True
    if name_lower.startswith(".env"):
        return True
    if _SECRET_NAME_PATTERN.search(name_lower) and suffix_lower not in _SUPPORTED_EXTENSIONS:
        return True
    # Even for supported extensions like .py/.js, block obvious secret filenames
    if re.search(r"(?:^|[._-])(secrets?|credentials?|id_rsa|id_ed25519)(?:[._-]|$)", name_lower):
        return True
    return False


def _is_minified_or_generated(filename_lower: str) -> bool:
    if filename_lower in _GENERATED_OR_LOCK_FILENAMES:
        return True
    return (
        filename_lower.endswith(".min.js")
        or filename_lower.endswith(".min.css")
        or filename_lower.endswith(".bundle.js")
        or filename_lower.endswith(".map")
        or filename_lower.endswith(".d.ts")
        or filename_lower.endswith(".pb.go")
        or filename_lower.endswith("_pb2.py")
    )


def classify_file_for_review(item: TreeItem, max_file_bytes: int) -> Optional[str]:
    """Return a skip reason string if excluded, or None if eligible for review."""
    if item.type != "blob":
        return "Not a regular file"

    posix = PurePosixPath(item.path.replace("\\", "/"))
    parts = posix.parts
    if any(part in IGNORED_PATH_SEGMENTS or part in _EXTRA_EXCLUDED_DIRS for part in parts):
        return "Excluded directory (dependency, build, cache, or vendor)"

    if is_secret_or_credential_path(item.path):
        return "Excluded security-sensitive or credential file"

    name_lower = posix.name.lower()
    if _is_minified_or_generated(name_lower):
        return "Excluded minified, generated, or lock file"

    if posix.suffix.lower() not in _SUPPORTED_EXTENSIONS:
        return "Unsupported file extension"

    if item.size is not None and item.size > max_file_bytes:
        return f"File exceeds individual size limit ({item.size:,} > {max_file_bytes:,} bytes)"

    if item.size is not None and item.size == 0:
        return "Empty file"

    return None


def select_repository_files(
    items: list[TreeItem],
    *,
    max_files: int,
    max_file_bytes: int,
    max_total_bytes: int,
) -> tuple[list[TreeItem], list[SkippedFile]]:
    """Select eligible source files within strict count and size bounds."""
    eligible: list[TreeItem] = []
    skipped: list[SkippedFile] = []
    accumulated_bytes = 0

    for item in items:
        if item.type != "blob":
            continue

        reason = classify_file_for_review(item, max_file_bytes)
        if reason is not None:
            skipped.append(SkippedFile(path=item.path, reason=reason))
            continue

        if len(eligible) >= max_files:
            skipped.append(
                SkippedFile(
                    path=item.path,
                    reason=f"Maximum repository review file limit reached ({max_files} files)",
                )
            )
            continue

        estimated_size = item.size or 0
        if accumulated_bytes + estimated_size > max_total_bytes:
            skipped.append(
                SkippedFile(
                    path=item.path,
                    reason=f"Maximum total source-size limit reached ({max_total_bytes:,} bytes)",
                )
            )
            continue

        eligible.append(item)
        accumulated_bytes += estimated_size

    return eligible, skipped

"""Guards on repo config that keep secrets out of git and out of the image (PLAN.md §9)."""

import subprocess
from fnmatch import fnmatch
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# File names that hold secrets, keys or Terraform state. The pre-commit hook runs this file,
# so this is the one list for both the hook and CI.
SECRET_FILE_PATTERNS = (".env", ".env.*", "*.pem", "*.key", "*.tfstate", "*.tfstate.*", "*.tfvars")
TRACKED_ON_PURPOSE = {".env.example"}
MAX_TRACKED_FILE_BYTES = 1_000_000


def _entries(ignore_file: str) -> set[str]:
    lines = (REPO_ROOT / ignore_file).read_text().splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def _tracked_files() -> list[Path]:
    # The index, so a file that is staged but not yet committed is included.
    listing = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    return [Path(name) for name in listing.stdout.split("\0") if name]


def _is_secret_file(path: Path) -> bool:
    return path.name not in TRACKED_ON_PURPOSE and any(
        fnmatch(path.name, pattern) for pattern in SECRET_FILE_PATTERNS
    )


# ---------- tracked files ----------
def test_tracked_files_include_no_secret_or_state_file() -> None:
    secret_files = [str(path) for path in _tracked_files() if _is_secret_file(path)]

    assert secret_files == []


def test_tracked_files_are_all_under_the_size_limit() -> None:
    present = [path for path in _tracked_files() if (REPO_ROOT / path).is_file()]

    large_files = [
        str(path) for path in present if (REPO_ROOT / path).stat().st_size > MAX_TRACKED_FILE_BYTES
    ]

    assert large_files == []


# ---------- .gitignore ----------
def test_gitignore_lists_env_file() -> None:
    assert ".env" in _entries(".gitignore")


def test_gitignore_keeps_env_example_tracked() -> None:
    assert "!.env.example" in _entries(".gitignore")


@pytest.mark.parametrize("pattern", ["*.tfstate", "*.tfvars", ".terraform/"], ids=str)
def test_gitignore_lists_terraform_state_and_variables(pattern: str) -> None:
    assert pattern in _entries(".gitignore")


# ---------- .dockerignore ----------
@pytest.mark.parametrize("pattern", [".env", ".git", "runs"], ids=str)
def test_dockerignore_excludes_secrets_and_local_state(pattern: str) -> None:
    assert pattern in _entries(".dockerignore")


# ---------- .env.example ----------
def test_env_example_contains_no_anthropic_key_value() -> None:
    lines = (REPO_ROOT / ".env.example").read_text().splitlines()

    key_lines = [line for line in lines if line.startswith("ANTHROPIC_API_KEY=")]

    assert key_lines == ["ANTHROPIC_API_KEY="]

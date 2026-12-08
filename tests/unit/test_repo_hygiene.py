"""Guards on repo config that keep secrets out of git and out of the image (PLAN.md §9)."""

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _entries(ignore_file: str) -> set[str]:
    lines = (REPO_ROOT / ignore_file).read_text().splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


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

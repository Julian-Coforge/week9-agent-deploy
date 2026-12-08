"""Catches a refactor that moves a mutation's target text, in the fast run, not the slow job."""

from pathlib import Path

from scripts.mutation_check import load, stale

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_mutations_file_has_no_stale_mutation() -> None:
    config = load(REPO_ROOT / "mutations.toml")

    assert stale(config) == []

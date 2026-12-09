"""Guards on the Terraform code, read with python-hcl2 so `make mutation` can break them.

Each .tf file is parsed into plain values (string quotes stripped, comments dropped), and the
tests assert on those values, so reformatting a file cannot break them. No Terraform binary or
AWS credentials are needed (PLAN.md §9, §10).
"""

from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any, cast

import hcl2
from hcl2 import SerializationOptions

REPO_ROOT = Path(__file__).resolve().parents[2]
TERRAFORM = REPO_ROOT / "infra/terraform"
CI_WORKFLOW = REPO_ROOT / ".github/workflows/ci.yml"
# The shared account's prefix (PLAN.md D13), written once in Terraform, as local.prefix.
PREFIX = "cohort2-teamjulian-underwriting"
# Provider default_tags, so every resource carries them (PLAN.md §4, D13).
EXPECTED_DEFAULT_TAGS = {
    "Cohort": "cohort2",
    "Team": "teamjulian",
    "Project": "underwriting",
    "owner": "${var.owner}",
    "env": "lab",
}
OPTIONS = SerializationOptions(with_comments=False, explicit_blocks=False, strip_string_quotes=True)


@cache
def _parsed(path: Path) -> dict[str, Any]:
    # parses().serialize() is typed (StartRule -> Any); hcl2.loads returns a bare dict, which
    # pyright strict reports as partially unknown.
    return cast(dict[str, Any], hcl2.parses(path.read_text()).serialize(OPTIONS))


def _tf_files() -> list[Path]:
    """Every .tf file, found by a glob so a new module is covered the day it lands."""
    return sorted(path for path in TERRAFORM.rglob("*.tf") if ".terraform" not in path.parts)


def _relative(path: Path) -> str:
    return str(path.relative_to(REPO_ROOT))


def _locals(path: Path) -> dict[str, Any]:
    return {key: value for block in _parsed(path).get("locals", []) for key, value in block.items()}


def _strings(value: object) -> Iterator[str]:
    """Every string in a parsed file, keys and block labels included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in cast(dict[str, object], value).items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in cast(list[object], value):
            yield from _strings(item)


def _prefix_literals() -> list[tuple[str, str]]:
    """(file, string) for each string in the Terraform code that contains the prefix."""
    return [
        (_relative(path), text)
        for path in _tf_files()
        for text in _strings(_parsed(path))
        if PREFIX in text
    ]


def _default_tags() -> dict[str, str]:
    [provider] = _parsed(TERRAFORM / "main.tf")["provider"]
    [default_tags] = provider["aws"]["default_tags"]
    return cast(dict[str, str], default_tags["tags"])


def _required_version() -> str:
    [block] = _parsed(TERRAFORM / "versions.tf")["terraform"]
    return cast(str, block["required_version"])


def _ci_terraform_versions() -> list[str]:
    """Every `terraform_version:` value in the CI workflow (there is no YAML parser installed)."""
    lines = CI_WORKFLOW.read_text().splitlines()
    pairs = (line.strip().partition(":") for line in lines)
    return [value.strip().strip("\"'") for key, _, value in pairs if key == "terraform_version"]


# ---------- tags ----------
def test_all_resources_have_cohort_team_project_tags() -> None:
    assert _default_tags() == EXPECTED_DEFAULT_TAGS


# ---------- prefix ----------
def test_prefix_local_is_the_shared_account_prefix() -> None:
    assert _locals(TERRAFORM / "main.tf")["prefix"] == PREFIX


def test_prefix_literal_is_written_once() -> None:
    # Comments are not parsed, so only code counts; every other name derives from local.prefix.
    assert _prefix_literals() == [("infra/terraform/main.tf", PREFIX)]


# ---------- versions ----------
def test_terraform_required_version_equals_ci_pin() -> None:
    # One exact version, so a plan made locally and CI's validate run the same Terraform.
    assert [f"= {version}" for version in _ci_terraform_versions()] == [_required_version()]

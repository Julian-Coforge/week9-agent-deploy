"""Guards on the Terraform code, read with python-hcl2 so `make mutation` can break them.

Each .tf file is parsed into plain values (string quotes stripped, comments dropped), and the
tests assert on those values, so reformatting a file cannot break them. No Terraform binary or
AWS credentials are needed (PLAN.md §9, §10).
"""

from functools import cache
from pathlib import Path
from typing import Any, cast

import hcl2
from hcl2 import SerializationOptions

REPO_ROOT = Path(__file__).resolve().parents[2]
TERRAFORM = REPO_ROOT / "infra/terraform"
CI_WORKFLOW = REPO_ROOT / ".github/workflows/ci.yml"
OPTIONS = SerializationOptions(with_comments=False, explicit_blocks=False, strip_string_quotes=True)


@cache
def _parsed(path: Path) -> dict[str, Any]:
    # parses().serialize() is typed (StartRule -> Any); hcl2.loads returns a bare dict, which
    # pyright strict reports as partially unknown.
    return cast(dict[str, Any], hcl2.parses(path.read_text()).serialize(OPTIONS))


def _required_version() -> str:
    [block] = _parsed(TERRAFORM / "versions.tf")["terraform"]
    return cast(str, block["required_version"])


def _ci_terraform_versions() -> list[str]:
    """Every `terraform_version:` value in the CI workflow (there is no YAML parser installed)."""
    lines = CI_WORKFLOW.read_text().splitlines()
    pairs = (line.strip().partition(":") for line in lines)
    return [value.strip().strip("\"'") for key, _, value in pairs if key == "terraform_version"]


# ---------- versions ----------
def test_terraform_required_version_equals_ci_pin() -> None:
    # One exact version, so a plan made locally and CI's validate run the same Terraform.
    assert [f"= {version}" for version in _ci_terraform_versions()] == [_required_version()]

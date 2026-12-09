"""Guards on the Terraform code, read with python-hcl2 so `make mutation` can break them.

Each .tf file is parsed into plain values (string quotes stripped, comments dropped), and the
tests assert on those values, so reformatting a file cannot break them. No Terraform binary or
AWS credentials are needed (PLAN.md §9, §10).
"""

from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple, cast

import hcl2
from hcl2 import SerializationOptions

REPO_ROOT = Path(__file__).resolve().parents[2]
TERRAFORM = REPO_ROOT / "infra/terraform"
IAM_MODULE = TERRAFORM / "modules/iam"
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
# Which policy templates each role gets (PLAN.md §9, D11). task_bedrock gains its template with
# the Bedrock variant (M6). exec_bedrock never gets execution_secret: a Bedrock task cannot read
# the OpenAI key.
EXPECTED_ROLE_POLICIES = {
    "exec_openai": ["execution_base", "execution_secret"],
    "exec_bedrock": ["execution_base"],
    "task_openai": [],
    "task_bedrock": [],
}
# Roles and their inline policies, plus the empty secret whose ARN exec_openai's policy names.
# No managed policy attachments and no aws_iam_policy.
IAM_MODULE_RESOURCE_TYPES = {"aws_iam_role", "aws_iam_role_policy", "aws_secretsmanager_secret"}
# What the module's policy placeholders are filled with: one repository, one log group, and the
# account id read at apply time, never written in the repo.
EXPECTED_POLICY_VALUES = {
    "account_id": "${data.aws_caller_identity.current.account_id}",
    "repository_arn": "arn:aws:ecr:${local.region}:${local.account_id}:repository/${local.prefix}",
    "log_group_arn": (
        "arn:aws:logs:${local.region}:${local.account_id}:log-group:/${local.prefix}/intake"
    ),
}
EXPECTED_IAM_MODULE_INPUTS = {
    "source": "./modules/iam",
    "prefix": "${local.prefix}",
    "account_id": "${local.account_id}",
    "repository_arn": "${local.repository_arn}",
    "log_group_arn": "${local.log_group_arn}",
}
# The value of a secret would be stored in Terraform state; the owner puts it from their shell.
SECRET_VALUE_RESOURCE = "aws_secretsmanager_secret_version"
OPTIONS = SerializationOptions(with_comments=False, explicit_blocks=False, strip_string_quotes=True)


class Resource(NamedTuple):
    """One resource block. References inside a body are local to its module."""

    module: str  # "root", or the folder name under modules/
    kind: str  # resource type, such as "aws_vpc"
    label: str  # the block's own name, such as "this"
    body: dict[str, Any]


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


def _module_of(path: Path) -> str:
    return "root" if path.parent == TERRAFORM else path.parent.name


def _resources(path: Path) -> list[Resource]:
    return [
        Resource(_module_of(path), kind, label, body)
        for block in _parsed(path).get("resource", [])
        for kind, named in block.items()
        for label, body in named.items()
    ]


def _resource_types(paths: list[Path]) -> set[str]:
    return {resource.kind for path in paths for resource in _resources(path)}


def _name_prefix(path: Path) -> str:
    """Root files name things from local.prefix; modules receive it as var.prefix."""
    return "${local.prefix}" if path.parent == TERRAFORM else "${var.prefix}"


def _unprefixed_names() -> list[str]:
    return [
        f"{_relative(path)}: {resource.body['name']}"
        for path in _tf_files()
        for resource in _resources(path)
        if "name" in resource.body and not str(resource.body["name"]).startswith(_name_prefix(path))
    ]


def _module_call(name: str) -> dict[str, Any]:
    [call] = [block[name] for block in _parsed(TERRAFORM / "main.tf")["module"] if name in block]
    return cast(dict[str, Any], call)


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


# ---------- IAM module ----------
def test_role_policy_map_equals_expected() -> None:
    assert _locals(IAM_MODULE / "main.tf")["role_policies"] == EXPECTED_ROLE_POLICIES


def test_iam_module_contains_only_roles_and_inline_policies() -> None:
    assert _resource_types(sorted(IAM_MODULE.glob("*.tf"))) == IAM_MODULE_RESOURCE_TYPES


def test_iam_module_inputs_come_from_root_locals() -> None:
    assert _module_call("iam") == EXPECTED_IAM_MODULE_INPUTS


def test_policy_values_name_one_repository_and_one_log_group() -> None:
    root_locals = _locals(TERRAFORM / "main.tf")

    policy_values = {key: root_locals.get(key) for key in EXPECTED_POLICY_VALUES}

    assert policy_values == EXPECTED_POLICY_VALUES


# ---------- secrets ----------
def test_no_secret_value_resource_anywhere() -> None:
    assert SECRET_VALUE_RESOURCE not in _resource_types(_tf_files())


# ---------- tags ----------
def test_all_resources_have_cohort_team_project_tags() -> None:
    assert _default_tags() == EXPECTED_DEFAULT_TAGS


# ---------- prefix ----------
def test_prefix_local_is_the_shared_account_prefix() -> None:
    assert _locals(TERRAFORM / "main.tf")["prefix"] == PREFIX


def test_prefix_literal_is_written_once() -> None:
    # Comments are not parsed, so only code counts; every other name derives from local.prefix.
    assert _prefix_literals() == [("infra/terraform/main.tf", PREFIX)]


def test_all_resource_names_start_with_prefix() -> None:
    assert _unprefixed_names() == []


# ---------- versions ----------
def test_terraform_required_version_equals_ci_pin() -> None:
    # One exact version, so a plan made locally and CI's validate run the same Terraform.
    assert [f"= {version}" for version in _ci_terraform_versions()] == [_required_version()]

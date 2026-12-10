"""Guards on the IAM and endpoint policy templates, read as JSON so `make mutation` can break them.

Terraform renders the same files with templatefile(); the `${...}` placeholders sit inside JSON
strings, so each template is valid JSON as written and no Terraform or credentials are needed.
"""

import json
import re
from pathlib import Path
from typing import Any, cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICIES = REPO_ROOT / "infra/terraform/modules/iam/policies"
# Endpoint policies, in the same policy language. Only bedrock-runtime has one (PLAN.md §9).
ENDPOINT_POLICIES = REPO_ROOT / "infra/terraform/modules/endpoints/policies"
BEDROCK_RUNTIME = "bedrock_runtime"
DEPLOYMENT_DOC = REPO_ROOT / "docs/DEPLOYMENT.md"
# Found by a glob, so a template added later is checked the day it lands.
TEMPLATES = sorted(path.name.removesuffix(".json.tftpl") for path in POLICIES.glob("*.json.tftpl"))
TRUST = "trust"
# Every action each permission policy grants, and nothing else. Adding one is a reviewed change
# here and a justification row in docs/DEPLOYMENT.md §A.
EXPECTED_ACTIONS = {
    "execution_base": {
        "ecr:GetAuthorizationToken",
        "ecr:BatchCheckLayerAvailability",
        "ecr:GetDownloadUrlForLayer",
        "ecr:BatchGetImage",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
    },
    "execution_secret": {"secretsmanager:GetSecretValue"},
    "task_bedrock": {"bedrock:InvokeModel"},
}
# The only Resource wildcards allowed (PLAN.md §9, D10), as (action, resource) pairs. ECR cannot
# scope a pull token. Log streams are named after the task id, so the stream part of the ARN is
# a wildcard inside the one log group; the group part stays exact.
ALLOWED_WILDCARD_RESOURCES = {
    ("ecr:GetAuthorizationToken", "*"),
    ("logs:CreateLogStream", "${log_group_arn}:log-stream:*"),
    ("logs:PutLogEvents", "${log_group_arn}:log-stream:*"),
}
# GPT-6.2 Sol on Bedrock is called through the us.openai.gpt-6.2-sol inference profile. IAM checks
# the profile and the model in each Region the profile routes to, which from us-east-1 is
# us-east-1 only (PLAN.md §9). The root builds both ARNs once.
BEDROCK_MODEL_RESOURCES = ["${bedrock_inference_profile_arn}", "${bedrock_foundation_model_arn}"]
# The account is shared with other teams, so this keeps out other accounts, not other teams
# (DEPLOYMENT.md §A). Terraform fills in the account id at apply time.
SOURCE_ACCOUNT_CONDITION = {"StringEquals": {"aws:SourceAccount": "${account_id}"}}
# An IAM action in backticks, such as `ecr:BatchGetImage`.
ACTION_IN_BACKTICKS = re.compile(r"`([a-z0-9-]+:[A-Za-z0-9*]+)`")


def _statements(policy: str, folder: Path = POLICIES) -> list[dict[str, Any]]:
    document = json.loads((folder / f"{policy}.json.tftpl").read_text())
    return cast(list[dict[str, Any]], document["Statement"])


def _as_list(value: str | list[str]) -> list[str]:
    """Action and Resource may be one string or a list of them."""
    return [value] if isinstance(value, str) else value


def _resources(policy: str, folder: Path = POLICIES) -> list[str]:
    return [resource for s in _statements(policy, folder) for resource in _as_list(s["Resource"])]


def _actions(policy: str) -> set[str]:
    # Indexing, not .get: a NotAction statement has no Action key, so it fails here instead of
    # granting everything else unseen.
    return {action for s in _statements(policy) for action in _as_list(s["Action"])}


def _wildcard_resources(policy: str) -> set[tuple[str, str]]:
    """Each (action, resource) pair whose resource holds a `*`. A NotResource statement fails."""
    return {
        (action, resource)
        for s in _statements(policy)
        for action in _as_list(s["Action"])
        for resource in _as_list(s["Resource"])
        if "*" in resource
    }


def _iam_section_rows() -> list[list[str]]:
    """Cells of each table row in DEPLOYMENT.md §A, the header and divider rows included."""
    section = DEPLOYMENT_DOC.read_text().partition("\n## A. IAM")[2].partition("\n## ")[0]
    rows = [line.strip() for line in section.splitlines() if line.strip().startswith("|")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]


def _justified_actions() -> set[str]:
    """Every action named in the Permission column (the second) of the §A table."""
    return {
        action for cells in _iam_section_rows() for action in ACTION_IN_BACKTICKS.findall(cells[1])
    }


def _wildcard_actions(policy: str) -> list[str]:
    return [
        action for s in _statements(policy) for action in _as_list(s["Action"]) if "*" in action
    ]


# ---------- exact actions ----------
@pytest.mark.parametrize("policy", EXPECTED_ACTIONS, ids=str)
def test_permission_policy_actions_equal_expected_set(policy: str) -> None:
    assert _actions(policy) == EXPECTED_ACTIONS[policy]


def test_policy_templates_equal_expected_set() -> None:
    # A template missing from EXPECTED_ACTIONS would grant actions no test has listed.
    assert set(TEMPLATES) == {*EXPECTED_ACTIONS, TRUST}


def test_task_role_bedrock_variant_allows_only_invoke_model_on_listed_arns() -> None:
    grants = [(_as_list(s["Action"]), _as_list(s["Resource"])) for s in _statements("task_bedrock")]

    assert grants == [(["bedrock:InvokeModel"], BEDROCK_MODEL_RESOURCES)]


# ---------- wildcards ----------
def test_execution_policy_resource_wildcards_equal_allowed_exceptions() -> None:
    permission_policies = [policy for policy in TEMPLATES if policy != TRUST]

    wildcards = {pair for policy in permission_policies for pair in _wildcard_resources(policy)}

    assert wildcards == ALLOWED_WILDCARD_RESOURCES


@pytest.mark.parametrize("policy", TEMPLATES, ids=str)
def test_policy_actions_contain_no_wildcard(policy: str) -> None:
    assert _wildcard_actions(policy) == []


# ---------- trust ----------
def test_trust_policy_lets_only_ecs_tasks_assume_the_role() -> None:
    grants = [(s["Principal"], _as_list(s["Action"])) for s in _statements(TRUST)]

    assert grants == [({"Service": "ecs-tasks.amazonaws.com"}, ["sts:AssumeRole"])]


def test_trust_policy_requires_source_account() -> None:
    assert [s.get("Condition") for s in _statements(TRUST)] == [SOURCE_ACCOUNT_CONDITION]


# ---------- bedrock-runtime endpoint policy ----------
def test_bedrock_endpoint_policy_resources_equal_task_role_resources() -> None:
    # A second fence: a role widened by mistake still cannot reach another model through the VPC.
    assert _resources(BEDROCK_RUNTIME, ENDPOINT_POLICIES) == _resources("task_bedrock")


def test_bedrock_endpoint_policy_allows_only_invoke_model() -> None:
    # Principal "*" is the endpoint-policy form: the task role still decides who may call.
    statements = _statements(BEDROCK_RUNTIME, ENDPOINT_POLICIES)

    grants = [(s["Effect"], s["Principal"], _as_list(s["Action"])) for s in statements]

    assert grants == [("Allow", "*", ["bedrock:InvokeModel"])]


# ---------- justification ----------
def test_every_policy_action_has_a_justification_row() -> None:
    granted = {action for policy in TEMPLATES for action in _actions(policy)}

    assert sorted(granted - _justified_actions()) == []

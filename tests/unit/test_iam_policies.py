"""Guards on the IAM policy templates, read as JSON so `make mutation` can break them (PLAN.md §9).

Terraform renders the same files with templatefile(); the `${...}` placeholders sit inside JSON
strings, so each template is valid JSON as written and no Terraform or credentials are needed.
"""

import json
from pathlib import Path
from typing import Any, cast

import pytest

POLICIES = Path(__file__).resolve().parents[2] / "infra/terraform/modules/iam/policies"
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
}


def _statements(policy: str) -> list[dict[str, Any]]:
    document = json.loads((POLICIES / f"{policy}.json.tftpl").read_text())
    return cast(list[dict[str, Any]], document["Statement"])


def _as_list(value: str | list[str]) -> list[str]:
    """Action and Resource may be one string or a list of them."""
    return [value] if isinstance(value, str) else value


def _actions(policy: str) -> set[str]:
    # Indexing, not .get: a NotAction statement has no Action key, so it fails here instead of
    # granting everything else unseen.
    return {action for s in _statements(policy) for action in _as_list(s["Action"])}


# ---------- exact actions ----------
@pytest.mark.parametrize("policy", EXPECTED_ACTIONS, ids=str)
def test_execution_policy_actions_equal_expected_set(policy: str) -> None:
    assert _actions(policy) == EXPECTED_ACTIONS[policy]

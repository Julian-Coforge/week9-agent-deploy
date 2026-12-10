"""Guards on the ECS container definitions, read as JSON so `make mutation` can break them.

modules/ecs renders the same files with templatefile(), one per task variant. The `${...}`
placeholders sit inside JSON strings, so each template is valid JSON as written and no Terraform
or credentials are needed (PLAN.md §9, §10).
"""

import json
from pathlib import Path
from typing import Any, cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = REPO_ROOT / "infra/terraform/modules/ecs/container_definitions"
VARIANTS = ["openai", "bedrock"]
# Every key each container sets. A new one (a user, a port, an environment file) is a reviewed
# change here. The Bedrock container has no `secrets`: its task role signs the calls, so there is
# no key to inject, and its execution role could not read one anyway.
EXPECTED_KEYS = {
    "openai": {
        "name",
        "image",
        "essential",
        "readonlyRootFilesystem",
        "command",
        "environment",
        "secrets",
        "logConfiguration",
    },
    "bedrock": {
        "name",
        "image",
        "essential",
        "readonlyRootFilesystem",
        "command",
        "environment",
        "logConfiguration",
    },
}
# cli.build_llm reads the first two (WEE-6, PLAN.md D15). The OpenAI SDK reads the third: the key
# is provisioned through Azure Foundry, so without it the task would send a Foundry key to
# api.openai.com. The key is not among them: it is a secret.
EXPECTED_OPENAI_ENVIRONMENT = [
    {"name": "UW_LLM_BACKEND", "value": "openai"},
    {"name": "UNDERWRITING_MODEL", "value": "gpt-6.2-sol"},
    {"name": "OPENAI_BASE_URL", "value": "${openai_base_url}"},
]
# bedrock_settings reads the profile id and the region (M6). The profile id comes from the same
# root local the IAM and endpoint ARNs are built from, so the task calls the model it may call.
EXPECTED_BEDROCK_ENVIRONMENT = [
    {"name": "UW_LLM_BACKEND", "value": "bedrock"},
    {"name": "UW_BEDROCK_MODEL_ID", "value": "${bedrock_inference_profile_id}"},
    {"name": "AWS_REGION", "value": "${region}"},
]
# ECS reads the value from Secrets Manager at start, with the execution role. It never sits in
# the task definition, the image or Terraform state.
EXPECTED_OPENAI_SECRETS = [{"name": "OPENAI_API_KEY", "valueFrom": "${openai_secret_arn}"}]


def _awslogs(stream_prefix: str) -> dict[str, Any]:
    """The group Terraform creates. No awslogs-create-group: the roles may not create log groups."""
    return {
        "logDriver": "awslogs",
        "options": {
            "awslogs-group": "${log_group_name}",
            "awslogs-region": "${region}",
            "awslogs-stream-prefix": stream_prefix,
        },
    }


# Each variant's streams sit under its own prefix in the one log group.
EXPECTED_LOGS = {variant: _awslogs(variant) for variant in VARIANTS}


def _container(variant: str) -> dict[str, Any]:
    """The one container in a variant's template; a second container fails here."""
    [container] = json.loads((TEMPLATES / f"{variant}.json.tftpl").read_text())
    return cast(dict[str, Any], container)


# ---------- every variant ----------
@pytest.mark.parametrize("variant", VARIANTS, ids=str)
def test_container_is_the_one_essential_intake_container(variant: str) -> None:
    container = _container(variant)

    assert container["name"] == "${container_name}"
    assert container["essential"] is True


@pytest.mark.parametrize("variant", VARIANTS, ids=str)
def test_container_sets_only_the_expected_keys(variant: str) -> None:
    assert set(_container(variant)) == EXPECTED_KEYS[variant]


@pytest.mark.parametrize("variant", VARIANTS, ids=str)
def test_container_image_is_pinned_by_digest(variant: str) -> None:
    assert _container(variant)["image"] == "${repository_url}@${image_digest}"


@pytest.mark.parametrize("variant", VARIANTS, ids=str)
def test_container_root_filesystem_is_read_only(variant: str) -> None:
    assert _container(variant)["readonlyRootFilesystem"] is True


@pytest.mark.parametrize("variant", VARIANTS, ids=str)
def test_container_runs_intake_on_the_bundled_test_input(variant: str) -> None:
    # The image's ENTRYPOINT is uw; docs/test_input.json is copied into the image.
    assert _container(variant)["command"] == ["run", "docs/test_input.json"]


@pytest.mark.parametrize("variant", VARIANTS, ids=str)
def test_container_ships_logs_to_the_intake_log_group_under_its_variant(variant: str) -> None:
    assert _container(variant)["logConfiguration"] == EXPECTED_LOGS[variant]


# ---------- openai ----------
def test_openai_container_environment_selects_backend_model_and_base_url() -> None:
    assert _container("openai")["environment"] == EXPECTED_OPENAI_ENVIRONMENT


def test_openai_container_reads_the_openai_key_from_the_secret_arn() -> None:
    assert _container("openai")["secrets"] == EXPECTED_OPENAI_SECRETS


# ---------- bedrock ----------
def test_bedrock_container_environment_selects_backend_profile_and_region() -> None:
    assert _container("bedrock")["environment"] == EXPECTED_BEDROCK_ENVIRONMENT


def test_bedrock_container_has_no_secrets() -> None:
    assert "secrets" not in _container("bedrock")

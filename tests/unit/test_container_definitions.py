"""Guards on the ECS container definitions, read as JSON so `make mutation` can break them.

modules/ecs renders the same files with templatefile(), one per task variant. The `${...}`
placeholders sit inside JSON strings, so each template is valid JSON as written and no Terraform
or credentials are needed (PLAN.md §9, §10).
"""

import json
from pathlib import Path
from typing import Any, cast

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = REPO_ROOT / "infra/terraform/modules/ecs/container_definitions"
# Every key the OpenAI container sets. A new one (a user, a port, an environment file) is a
# reviewed change here.
EXPECTED_OPENAI_KEYS = {
    "name",
    "image",
    "essential",
    "readonlyRootFilesystem",
    "command",
    "environment",
    "secrets",
    "logConfiguration",
}
# cli.build_llm reads the first two (WEE-6, PLAN.md D15). The OpenAI SDK reads the third: the key
# is provisioned through Azure Foundry, so without it the task would send a Foundry key to
# api.openai.com. The key is not among them: it is a secret.
EXPECTED_OPENAI_ENVIRONMENT = [
    {"name": "UW_LLM_BACKEND", "value": "openai"},
    {"name": "UNDERWRITING_MODEL", "value": "gpt-6.2-sol"},
    {"name": "OPENAI_BASE_URL", "value": "${openai_base_url}"},
]
# ECS reads the value from Secrets Manager at start, with the execution role. It never sits in
# the task definition, the image or Terraform state.
EXPECTED_OPENAI_SECRETS = [{"name": "OPENAI_API_KEY", "valueFrom": "${openai_secret_arn}"}]
# The group Terraform creates. No awslogs-create-group: the roles may not create log groups.
EXPECTED_OPENAI_LOGS = {
    "logDriver": "awslogs",
    "options": {
        "awslogs-group": "${log_group_name}",
        "awslogs-region": "${region}",
        "awslogs-stream-prefix": "openai",
    },
}


def _container(variant: str) -> dict[str, Any]:
    """The one container in a variant's template; a second container fails here."""
    [container] = json.loads((TEMPLATES / f"{variant}.json.tftpl").read_text())
    return cast(dict[str, Any], container)


def test_openai_container_is_the_one_essential_intake_container() -> None:
    container = _container("openai")

    assert container["name"] == "${container_name}"
    assert container["essential"] is True


def test_openai_container_sets_only_the_expected_keys() -> None:
    assert set(_container("openai")) == EXPECTED_OPENAI_KEYS


def test_openai_container_image_is_pinned_by_digest() -> None:
    assert _container("openai")["image"] == "${repository_url}@${image_digest}"


def test_openai_container_root_filesystem_is_read_only() -> None:
    assert _container("openai")["readonlyRootFilesystem"] is True


def test_openai_container_runs_intake_on_the_bundled_test_input() -> None:
    # The image's ENTRYPOINT is uw; docs/test_input.json is copied into the image.
    assert _container("openai")["command"] == ["run", "docs/test_input.json"]


def test_openai_container_environment_selects_backend_model_and_base_url() -> None:
    assert _container("openai")["environment"] == EXPECTED_OPENAI_ENVIRONMENT


def test_openai_container_reads_the_openai_key_from_the_secret_arn() -> None:
    assert _container("openai")["secrets"] == EXPECTED_OPENAI_SECRETS


def test_openai_container_ships_logs_to_the_intake_log_group() -> None:
    assert _container("openai")["logConfiguration"] == EXPECTED_OPENAI_LOGS

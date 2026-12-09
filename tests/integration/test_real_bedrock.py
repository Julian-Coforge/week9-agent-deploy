"""Slow, paid check that the Bedrock adapter talks to the real Converse API.

One call of a few hundred tokens on us.openai.gpt-6.2-sol: a fraction of a cent. It runs only
with the owner's go-ahead, so it is marked `eval` as well as `slow`: `make test-slow` and CI
deselect it. Sign in first, then run it with the Power User profile:
    aws sso login --sso-session cohort2
    AWS_PROFILE=cohort2-power pytest -m eval -rs tests/integration/test_real_bedrock.py

The timeout is 120 seconds because the first request with a new output schema can take about
90 seconds while Bedrock compiles it.
"""

import os

import pytest
from dotenv import load_dotenv

from underwriting.adapters.bedrock import bedrock_settings, build_bedrock_llm
from underwriting.ports import LLMRequest

load_dotenv()  # so AWS_PROFILE, AWS_REGION and UW_BEDROCK_MODEL_ID kept in .env are used

pytestmark = [
    pytest.mark.slow,
    pytest.mark.eval,
    pytest.mark.skipif(
        not os.environ.get("AWS_PROFILE"),
        reason="AWS_PROFILE not set: the real Bedrock test needs an AWS profile (cohort2-power)",
    ),
]

REQUEST = LLMRequest(
    system="Reply with the JSON object the schema describes.",
    user='Set "answer" to the word ok.',
    output_schema={
        "type": "object",
        "properties": {"answer": {"type": "string"}},
        "required": ["answer"],
        "additionalProperties": False,
    },
    prompt_version="bedrock_smoke_v1",
    # Room for low-effort reasoning, which counts against max_tokens, and the short answer.
    max_tokens=256,
)


def test_real_bedrock_complete_returns_text() -> None:
    llm = build_bedrock_llm(bedrock_settings(os.environ), timeout_seconds=120.0)

    response = llm.complete(REQUEST)

    assert "ok" in response.content.lower()
    assert response.output_tokens > 0

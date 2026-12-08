"""Slow, paid check that the OpenAI adapter talks to the real Responses API.

Deselected by default and in CI. One call of a few tokens. Run locally with:
    pytest -m eval -rs tests/eval/test_real_openai.py
"""

import os

import pytest
from dotenv import load_dotenv

from underwriting.adapters.openai_llm import build_openai_llm
from underwriting.ports import LLMRequest

load_dotenv()  # so the skip condition below sees a key kept in .env

pytestmark = [
    pytest.mark.slow,
    pytest.mark.eval,
    pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set"),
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
    prompt_version="openai_smoke_v1",
    max_tokens=512,
)


def test_real_openai_complete_returns_text() -> None:
    response = build_openai_llm("gpt-6.2-sol", timeout_seconds=60.0).complete(REQUEST)

    assert "ok" in response.content
    assert response.model.startswith("gpt-6.2-sol")
    assert response.output_tokens > 0

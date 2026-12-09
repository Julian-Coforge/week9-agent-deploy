"""Slow, free check that the Ollama adapter talks to a real local Ollama server.

Needs `ollama serve` running and `ollama pull llama3.2:3b` done. Deselected by default
and in CI. Run locally with `make test-slow`, or:
    pytest -m slow -rs tests/integration/test_real_ollama.py
"""

import os
import urllib.error
import urllib.request

import pytest
from dotenv import load_dotenv

from underwriting.adapters.ollama_llm import DEFAULT_OLLAMA_HOST, build_ollama_llm
from underwriting.ports import LLMRequest

load_dotenv()  # so OLLAMA_HOST and UW_OLLAMA_MODEL kept in .env are used

HOST = os.environ.get("OLLAMA_HOST", DEFAULT_OLLAMA_HOST)
PROBE_TIMEOUT_SECONDS = 2.0


def _ollama_is_running(host: str) -> bool:
    base = host if "://" in host else f"http://{host}"
    try:
        with urllib.request.urlopen(f"{base.rstrip('/')}/api/tags", timeout=PROBE_TIMEOUT_SECONDS):
            return True
    except (urllib.error.URLError, TimeoutError):
        return False


pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not _ollama_is_running(HOST), reason=f"no Ollama server at {HOST}"),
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
    prompt_version="ollama_smoke_v1",
    max_tokens=64,
)


def test_real_ollama_complete_returns_text() -> None:
    # A 3B model on a laptop: the first call also loads the model into memory.
    response = build_ollama_llm(os.environ, timeout_seconds=120.0).complete(REQUEST)

    assert "ok" in response.content.lower()
    assert response.output_tokens > 0

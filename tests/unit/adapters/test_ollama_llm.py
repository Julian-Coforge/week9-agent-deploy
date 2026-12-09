"""Ollama adapter against a scripted HTTP transport: no socket, no Ollama server."""

import io
import json
import urllib.error
from email.message import Message
from typing import Any

import pytest

from underwriting.adapters.ollama_llm import OllamaLLM, build_ollama_llm
from underwriting.domain.errors import PermanentError, ProviderUnavailableError, TransientError
from underwriting.ports import LLMRequest, LLMResponse

HOST = "http://ollama:11434"
MODEL = "llama3.2:3b"
TIMEOUT_SECONDS = 60.0

REQUEST = LLMRequest(
    system="system prompt",
    user="user prompt",
    output_schema={"type": "object"},
    prompt_version="intake_v1",
    max_tokens=1024,
)


def _body(**overrides: Any) -> bytes:
    """A non-streaming /api/chat reply, shaped like Ollama's. Overrides replace top-level keys."""
    reply: dict[str, Any] = {
        "model": MODEL,
        "message": {"role": "assistant", "content": '{"ok": true}'},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 1220,
        "eval_count": 145,
    }
    reply.update(overrides)
    return json.dumps(reply).encode()


class ScriptedPost:
    """Records each POST and returns a scripted body or raises a scripted error."""

    def __init__(self, outcome: bytes | Exception) -> None:
        self._outcome = outcome
        self.calls: list[tuple[str, dict[str, Any], float]] = []

    def __call__(self, url: str, body: bytes, timeout_seconds: float) -> bytes:
        self.calls.append((url, json.loads(body), timeout_seconds))
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


def _adapter(outcome: bytes | Exception) -> tuple[OllamaLLM, ScriptedPost]:
    post = ScriptedPost(outcome)
    return OllamaLLM(post, host=HOST, model=MODEL, timeout_seconds=TIMEOUT_SECONDS), post


def _http_error(status: int) -> urllib.error.HTTPError:
    # A real body stream: with fp=None, HTTPError opens a temp file that is never closed.
    body = io.BytesIO(b'{"error": "scripted"}')
    return urllib.error.HTTPError(f"{HOST}/api/chat", status, "error", Message(), body)


# ---------- request ----------
def test_ollama_complete_maps_request_to_chat_payload() -> None:
    llm, post = _adapter(_body())

    llm.complete(REQUEST)

    assert post.calls[0][1] == {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "user prompt"},
        ],
        "stream": False,
        "format": {"type": "object"},
        "options": {"temperature": 0, "num_predict": 1024},
    }


def test_ollama_complete_posts_to_the_host_chat_endpoint() -> None:
    llm, post = _adapter(_body())

    llm.complete(REQUEST)

    assert post.calls[0][0] == "http://ollama:11434/api/chat"


def test_ollama_complete_passes_its_timeout_to_the_transport() -> None:
    llm, post = _adapter(_body())

    llm.complete(REQUEST)

    assert post.calls[0][2] == TIMEOUT_SECONDS


# ---------- response ----------
def test_ollama_complete_parses_response_into_llm_response() -> None:
    llm, _ = _adapter(_body())

    response = llm.complete(REQUEST)

    assert response == LLMResponse(
        content='{"ok": true}', input_tokens=1220, output_tokens=145, model=MODEL
    )


def test_ollama_complete_records_token_counts_from_eval_count_fields() -> None:
    llm, _ = _adapter(_body(prompt_eval_count=700, eval_count=90))

    response = llm.complete(REQUEST)

    assert (response.input_tokens, response.output_tokens) == (700, 90)


def test_ollama_complete_without_prompt_eval_count_records_zero_input_tokens() -> None:
    # Ollama leaves prompt_eval_count out when the whole prompt came from its cache.
    reply = json.loads(_body())
    del reply["prompt_eval_count"]
    llm, _ = _adapter(json.dumps(reply).encode())

    response = llm.complete(REQUEST)

    assert response.input_tokens == 0


def test_ollama_complete_when_output_hits_num_predict_raises_permanent_error() -> None:
    llm, _ = _adapter(_body(done_reason="length"))

    with pytest.raises(PermanentError, match="max_tokens=1024"):
        llm.complete(REQUEST)


def test_ollama_complete_with_empty_content_raises_transient_error() -> None:
    llm, _ = _adapter(_body(message={"role": "assistant", "content": ""}))

    with pytest.raises(TransientError, match="no content"):
        llm.complete(REQUEST)


def test_ollama_complete_with_non_json_body_raises_parse_error() -> None:
    llm, _ = _adapter(b"<html>502 Bad Gateway</html>")

    with pytest.raises(PermanentError, match="not JSON"):
        llm.complete(REQUEST)


@pytest.mark.parametrize(
    "body",
    [
        b"[]",
        _body(message="not an object"),
        _body(message={"role": "assistant"}),
        _body(eval_count="many"),
    ],
    ids=["not_an_object", "message_not_an_object", "no_content", "count_not_a_number"],
)
def test_ollama_complete_with_unexpected_body_shape_raises_permanent_error(body: bytes) -> None:
    llm, _ = _adapter(body)

    with pytest.raises(PermanentError, match="unexpected shape"):
        llm.complete(REQUEST)


# ---------- transport errors ----------
def test_ollama_complete_with_connection_refused_raises_llm_unavailable() -> None:
    llm, _ = _adapter(urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")))

    with pytest.raises(ProviderUnavailableError, match="ollama:11434"):
        llm.complete(REQUEST)


def test_ollama_complete_with_unknown_host_raises_llm_unavailable() -> None:
    llm, _ = _adapter(urllib.error.URLError(OSError(8, "nodename nor servname provided")))

    with pytest.raises(ProviderUnavailableError):
        llm.complete(REQUEST)


@pytest.mark.parametrize(
    "error",
    [TimeoutError("timed out"), urllib.error.URLError(TimeoutError("timed out"))],
    ids=["while_reading", "while_connecting"],
)
def test_ollama_complete_with_timeout_raises_transient_error(error: Exception) -> None:
    llm, _ = _adapter(error)

    with pytest.raises(TransientError, match="timed out"):
        llm.complete(REQUEST)


@pytest.mark.parametrize(
    ("status", "expected"),
    [(404, PermanentError), (400, PermanentError), (500, TransientError), (503, TransientError)],
    ids=["model_not_pulled", "bad_request", "server_error", "overloaded"],
)
def test_ollama_complete_with_http_error_status_raises_mapped_error(
    status: int, expected: type[Exception]
) -> None:
    llm, _ = _adapter(_http_error(status))

    with pytest.raises((PermanentError, TransientError)) as raised:
        llm.complete(REQUEST)

    assert raised.type is expected


def test_ollama_complete_with_model_not_pulled_names_the_pull_command() -> None:
    llm, _ = _adapter(_http_error(404))

    with pytest.raises(PermanentError, match=r"ollama pull llama3\.2:3b"):
        llm.complete(REQUEST)


# ---------- build_ollama_llm: model and host come from env ----------
def test_build_ollama_llm_with_env_unset_uses_llama3_2_3b() -> None:
    post = ScriptedPost(_body())

    build_ollama_llm({}, TIMEOUT_SECONDS, post).complete(REQUEST)

    assert post.calls[0][1]["model"] == "llama3.2:3b"


def test_build_ollama_llm_with_env_unset_uses_localhost() -> None:
    post = ScriptedPost(_body())

    build_ollama_llm({}, TIMEOUT_SECONDS, post).complete(REQUEST)

    assert post.calls[0][0] == "http://localhost:11434/api/chat"


def test_build_ollama_llm_reads_model_from_uw_ollama_model() -> None:
    post = ScriptedPost(_body())

    build_ollama_llm({"UW_OLLAMA_MODEL": "llama3.2:1b"}, TIMEOUT_SECONDS, post).complete(REQUEST)

    assert post.calls[0][1]["model"] == "llama3.2:1b"


@pytest.mark.parametrize(
    "host",
    ["http://ollama:11434", "http://ollama:11434/", "ollama:11434"],
    ids=["full_url", "trailing_slash", "no_scheme"],
)
def test_build_ollama_llm_reads_host_from_ollama_host(host: str) -> None:
    post = ScriptedPost(_body())

    build_ollama_llm({"OLLAMA_HOST": host}, TIMEOUT_SECONDS, post).complete(REQUEST)

    assert post.calls[0][0] == "http://ollama:11434/api/chat"


def test_build_ollama_llm_passes_timeout_to_the_transport() -> None:
    post = ScriptedPost(_body())

    build_ollama_llm({}, 0.5, post).complete(REQUEST)

    assert post.calls[0][2] == 0.5

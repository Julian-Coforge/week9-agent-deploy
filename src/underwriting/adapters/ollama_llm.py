"""Ollama adapter: the only module that makes an HTTP request with the standard library.

It turns an ``LLMRequest`` into one non-streaming ``POST /api/chat`` with the output
JSON schema as Ollama's structured-output ``format``, and turns the reply into our own
``LLMResponse``. There is no Ollama SDK: the standard library keeps the image free of
extra packages, which matters on an air-gapped host where nothing can be installed
later (PLAN.md §2b). Transport errors are mapped onto the pipeline's
transient/permanent taxonomy here, once.
"""

import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Protocol, cast

from underwriting.domain.errors import PermanentError, ProviderUnavailableError, TransientError
from underwriting.ports import LLMRequest, LLMResponse

DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"
CHAT_PATH = "/api/chat"

# Ollama reports this done_reason when generation stopped at num_predict (our max_tokens).
_TRUNCATED = "length"
_MODEL_NOT_FOUND = 404
_FIRST_SERVER_ERROR = 500


class HttpPost(Protocol):
    """Sends ``body`` to ``url`` and returns the response body.

    Raises the standard library's own errors: ``urllib.error.HTTPError`` for a non-2xx
    status, ``urllib.error.URLError`` when no connection is made, ``TimeoutError``.
    """

    def __call__(self, url: str, body: bytes, timeout_seconds: float) -> bytes: ...


def urllib_post(
    url: str, body: bytes, timeout_seconds: float
) -> bytes:  # pragma: no cover - real network, exercised by the slow test
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        body_read: bytes = response.read()
        return body_read


def _classify_http_status(status: int) -> type[TransientError] | type[PermanentError]:
    return TransientError if status >= _FIRST_SERVER_ERROR else PermanentError


class OllamaLLM:
    """``LLMClient`` backed by a local Ollama server's chat API.

    ``temperature`` is 0 so the same input gives the same profile as far as the model
    allows. Retries belong to the pipeline's retry policy, not to this adapter.
    """

    def __init__(self, post: HttpPost, host: str, model: str, timeout_seconds: float) -> None:
        self._post = post
        self._url = f"{host}{CHAT_PATH}"
        self._host = host
        self._model = model
        self._timeout_seconds = timeout_seconds

    def _payload(self, request: LLMRequest) -> bytes:
        return json.dumps(
            {
                "model": self._model,
                "messages": [
                    {"role": "system", "content": request.system},
                    {"role": "user", "content": request.user},
                ],
                "stream": False,
                "format": request.output_schema,
                "options": {"temperature": 0, "num_predict": request.max_tokens},
            }
        ).encode()

    def _send(self, request: LLMRequest) -> bytes:
        try:
            return self._post(self._url, self._payload(request), self._timeout_seconds)
        except urllib.error.HTTPError as error:
            error.close()  # the error carries the open response body; release the connection
            if error.code == _MODEL_NOT_FOUND:
                raise PermanentError(
                    f"Ollama has no model {self._model!r}: run `ollama pull {self._model}`"
                ) from error
            raise _classify_http_status(error.code)(f"Ollama returned HTTP {error.code}") from error
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise TransientError(f"Ollama at {self._host} timed out") from error
            # Nothing is listening, or the host name does not resolve: retrying cannot help.
            raise ProviderUnavailableError(
                f"Ollama is not reachable at {self._host}: {error.reason}"
            ) from error
        except TimeoutError as error:
            raise TransientError(f"Ollama at {self._host} timed out") from error

    def complete(self, request: LLMRequest) -> LLMResponse:
        reply = _parse_reply(self._send(request))
        message = reply.get("message")
        if not isinstance(message, dict) or "content" not in message:
            raise PermanentError("Ollama returned a reply of unexpected shape")
        if reply.get("done_reason") == _TRUNCATED:
            raise PermanentError(f"output hit max_tokens={request.max_tokens}")
        content = str(cast(dict[str, object], message)["content"])
        if not content:
            raise TransientError("Ollama reply had no content")

        return LLMResponse(
            content=content,
            # Ollama leaves prompt_eval_count out when the whole prompt came from its cache.
            input_tokens=_count(reply, "prompt_eval_count"),
            output_tokens=_count(reply, "eval_count"),
            model=str(reply.get("model", self._model)),
        )


def _parse_reply(raw: bytes) -> dict[str, object]:
    try:
        reply: object = json.loads(raw)
    except json.JSONDecodeError as error:
        raise PermanentError("Ollama returned a body that is not JSON") from error
    if not isinstance(reply, dict):
        raise PermanentError("Ollama returned a reply of unexpected shape")
    return cast(dict[str, object], reply)


def _count(reply: dict[str, object], key: str) -> int:
    value = reply.get(key, 0)
    if not isinstance(value, int):
        raise PermanentError("Ollama returned a reply of unexpected shape")
    return value


def _normalise_host(host: str) -> str:
    """``OLLAMA_HOST`` as the Ollama CLI accepts it, as a base URL: scheme, no trailing slash."""
    with_scheme = host if "://" in host else f"http://{host}"
    return with_scheme.rstrip("/")


def build_ollama_llm(
    env: Mapping[str, str], timeout_seconds: float, post: HttpPost = urllib_post
) -> OllamaLLM:
    """The ``OllamaLLM`` for ``UW_OLLAMA_MODEL`` on ``OLLAMA_HOST``, local defaults otherwise."""
    return OllamaLLM(
        post,
        host=_normalise_host(env.get("OLLAMA_HOST", DEFAULT_OLLAMA_HOST)),
        model=env.get("UW_OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        timeout_seconds=timeout_seconds,
    )

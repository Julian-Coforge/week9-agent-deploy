"""OpenAI adapter against a fake SDK client and a mocked HTTP layer: no network, no key."""

import json
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import httpx2
import openai
import pytest

from underwriting.adapters.openai_llm import OpenAILLM, classify_sdk_error
from underwriting.domain.errors import PermanentError, ProviderUnavailableError, TransientError
from underwriting.ports import LLMRequest, LLMResponse

REQUEST = LLMRequest(
    system="system prompt",
    user="user prompt",
    output_schema={"type": "object"},
    prompt_version="intake_v1",
    max_tokens=4096,
)

HTTP_REQUEST = httpx2.Request("POST", "https://api.openai.com/v1/responses")


def _text_item(text: str) -> SimpleNamespace:
    content = [SimpleNamespace(type="output_text", text=text)]
    return SimpleNamespace(type="message", content=content)


def _refusal_item() -> SimpleNamespace:
    content = [SimpleNamespace(type="refusal", refusal="I cannot help with that")]
    return SimpleNamespace(type="message", content=content)


def _response(
    text: str = '{"ok": true}',
    status: str = "completed",
    incomplete_reason: str | None = None,
    items: list[SimpleNamespace] | None = None,
    usage: SimpleNamespace | None = None,
) -> SimpleNamespace:
    """The parts of an SDK ``Response`` the adapter reads. 214 output includes 64 reasoning."""
    reasoning = SimpleNamespace(type="reasoning", summary=[])
    return SimpleNamespace(
        status=status,
        incomplete_details=SimpleNamespace(reason=incomplete_reason),
        output=[reasoning, _text_item(text)] if items is None else items,
        output_text=text if items is None else "",
        model="gpt-6.2-sol",
        usage=usage
        or SimpleNamespace(
            input_tokens=712,
            output_tokens=214,
            output_tokens_details=SimpleNamespace(reasoning_tokens=64),
        ),
    )


def _status_error(
    cls: type[openai.APIStatusError], status: int, code: str | None = None
) -> openai.APIStatusError:
    response = httpx2.Response(status, request=HTTP_REQUEST)
    return cls("error", response=response, body={"code": code})


class _FakeResponses:
    def __init__(self, outcome: Any) -> None:
        self._outcome = outcome
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


def _adapter(outcome: Any) -> tuple[OpenAILLM, _FakeResponses]:
    responses = _FakeResponses(outcome)
    client: Any = SimpleNamespace(responses=responses)
    return OpenAILLM(client, model="gpt-6.2-sol", effort="low"), responses


# ---------- success ----------
def test_openai_complete_parses_response_into_llm_response() -> None:
    adapter, _ = _adapter(_response())

    assert adapter.complete(REQUEST) == LLMResponse(
        content='{"ok": true}', input_tokens=712, output_tokens=214, model="gpt-6.2-sol"
    )


def test_openai_complete_maps_request_to_responses_payload() -> None:
    adapter, responses = _adapter(_response())

    adapter.complete(REQUEST)

    assert responses.calls == [
        {
            "model": "gpt-6.2-sol",
            "instructions": "system prompt",
            "input": "user prompt",
            "max_output_tokens": 4096,
            "reasoning": {"effort": "low"},
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "agent_output",
                    "schema": {"type": "object"},
                    "strict": True,
                }
            },
            "store": False,
        }
    ]


def test_openai_complete_sends_configured_effort() -> None:
    responses = _FakeResponses(_response())
    client: Any = SimpleNamespace(responses=responses)

    OpenAILLM(client, model="gpt-6.2-sol", effort="high").complete(REQUEST)

    assert responses.calls[0]["reasoning"] == {"effort": "high"}


# ---------- error mapping ----------
@pytest.mark.parametrize(
    "error",
    [
        openai.APITimeoutError(request=HTTP_REQUEST),
        openai.APIConnectionError(request=HTTP_REQUEST),
        _status_error(openai.RateLimitError, 429),
        _status_error(openai.InternalServerError, 500),
    ],
    ids=["timeout", "connection", "rate-limit", "server-error"],
)
def test_openai_complete_with_retryable_sdk_error_raises_transient_error(error: Exception) -> None:
    adapter, _ = _adapter(error)

    with pytest.raises(TransientError):
        adapter.complete(REQUEST)


def test_openai_complete_with_authentication_error_raises_permanent_error() -> None:
    adapter, _ = _adapter(_status_error(openai.AuthenticationError, 401))

    with pytest.raises(PermanentError):
        adapter.complete(REQUEST)


def test_openai_complete_with_bad_request_error_raises_permanent_error() -> None:
    adapter, _ = _adapter(_status_error(openai.BadRequestError, 400))

    with pytest.raises(PermanentError):
        adapter.complete(REQUEST)


def test_openai_complete_with_refusal_raises_permanent_error() -> None:
    adapter, _ = _adapter(_response(items=[_refusal_item()]))

    with pytest.raises(PermanentError, match="refused"):
        adapter.complete(REQUEST)


def test_openai_complete_when_output_hits_token_limit_raises_permanent_error() -> None:
    adapter, _ = _adapter(_response(status="incomplete", incomplete_reason="max_output_tokens"))

    with pytest.raises(PermanentError, match="max_tokens=4096"):
        adapter.complete(REQUEST)


def test_openai_complete_when_content_is_filtered_raises_permanent_error() -> None:
    adapter, _ = _adapter(_response(status="incomplete", incomplete_reason="content_filter"))

    with pytest.raises(PermanentError, match="content_filter"):
        adapter.complete(REQUEST)


def test_openai_complete_when_response_failed_raises_transient_error() -> None:
    adapter, _ = _adapter(_response(status="failed"))

    with pytest.raises(TransientError, match="failed"):
        adapter.complete(REQUEST)


def test_openai_complete_without_output_text_raises_transient_error() -> None:
    adapter, _ = _adapter(_response(items=[]))

    with pytest.raises(TransientError, match="no output text"):
        adapter.complete(REQUEST)


def test_openai_complete_without_usage_raises_transient_error() -> None:
    # A response with no token counts cannot be priced, and an unpriced call must not pass.
    response = _response()
    response.usage = None
    adapter, _ = _adapter(response)

    with pytest.raises(TransientError, match="no usage"):
        adapter.complete(REQUEST)


# ---------- every SDK error class has a reviewed classification ----------
T, P, U = TransientError, PermanentError, ProviderUnavailableError

# Every public error class the pinned SDK exports, with the HTTP status the SDK raises it for
# (None: not an HTTP error) and the category we expect. A class missing from this table
# fails the build, so an SDK upgrade cannot add an error nobody has classified.
EXPECTED_SDK_ERRORS: dict[str, tuple[int | None, type[Exception]]] = {
    # not HTTP errors
    "OpenAIError": (None, P),  # includes a missing OPENAI_API_KEY when the client is built
    "APIError": (None, P),
    "APIConnectionError": (None, T),
    "APITimeoutError": (None, T),
    "APIResponseValidationError": (200, P),
    "ContentFilterFinishReasonError": (None, P),
    "LengthFinishReasonError": (None, P),
    "WebSocketConnectionClosedError": (None, P),  # the adapter opens no websocket
    "WebSocketQueueFullError": (None, P),
    # generic status error: classified by its status
    "APIStatusError": (500, T),
    # 4xx: the request must change, so retrying cannot help
    "BadRequestError": (400, P),
    "NotFoundError": (404, P),
    "UnprocessableEntityError": (422, P),
    # U (ProviderUnavailableError): our key or account cannot use this provider at all
    "AuthenticationError": (401, U),
    "OAuthError": (401, U),
    "PermissionDeniedError": (403, U),
    # 4xx worth retrying: the same request can succeed shortly
    "ConflictError": (409, T),
    "RateLimitError": (429, T),
    # 5xx: server-side and usually temporary
    "InternalServerError": (500, T),
}

SDK_ERROR_NAMES = {
    name
    for name, value in list(vars(openai).items())
    if isinstance(value, type)
    and issubclass(value, openai.OpenAIError)
    and not name.startswith("_")
}


def _instance_of(error_class: Any, status: int | None) -> Exception:
    """Build an SDK error the way the SDK does, whatever its constructor needs."""
    response_status = 500 if status is None else status
    response = httpx2.Response(response_status, request=HTTP_REQUEST)
    constructors: list[Callable[[], Exception]] = [
        lambda: error_class("e", response=response, body=None),
        lambda: error_class(request=HTTP_REQUEST),
        lambda: error_class(response=response, body=None),
        lambda: error_class("e", request=HTTP_REQUEST, body=None),
        lambda: error_class("e"),
        lambda: error_class(),
        lambda: error_class(completion=SimpleNamespace(usage=None)),
        lambda: error_class("e", unsent_messages=[]),
    ]
    return next(_first_that_builds(constructors))


def _first_that_builds(constructors: list[Callable[[], Exception]]) -> Iterator[Exception]:
    for build in constructors:
        try:
            yield build()
        except TypeError:
            continue


def test_every_sdk_error_class_has_an_expected_classification() -> None:
    unclassified = SDK_ERROR_NAMES - EXPECTED_SDK_ERRORS.keys()

    assert unclassified == set()


def test_expected_classifications_name_only_real_sdk_errors() -> None:
    unknown = EXPECTED_SDK_ERRORS.keys() - SDK_ERROR_NAMES

    assert unknown == set()


@pytest.mark.parametrize(
    ("name", "status", "expected"),
    [(name, status, expected) for name, (status, expected) in sorted(EXPECTED_SDK_ERRORS.items())],
    ids=sorted(EXPECTED_SDK_ERRORS),
)
def test_classify_sdk_error_maps_sdk_error_to_expected_category(
    name: str, status: int | None, expected: type[Exception]
) -> None:
    error = _instance_of(getattr(openai, name), status)

    result = classify_sdk_error(error)

    assert result is expected


def test_classify_sdk_error_exhausted_quota_means_provider_unavailable() -> None:
    # OpenAI reports a spent budget as a 429. It does not clear within our backoff window.
    error = _status_error(openai.RateLimitError, 429, code="insufficient_quota")

    assert classify_sdk_error(error) is ProviderUnavailableError


def test_classify_sdk_error_bad_request_is_not_provider_unavailable() -> None:
    error = _status_error(openai.BadRequestError, 400)

    assert classify_sdk_error(error) is PermanentError


# ---------- the real SDK over a mocked HTTP layer ----------
STATUS_CLASSIFICATION = [
    (400, PermanentError),
    (401, ProviderUnavailableError),
    (402, ProviderUnavailableError),
    (403, ProviderUnavailableError),
    (404, PermanentError),
    (408, TransientError),
    (409, TransientError),
    (413, PermanentError),
    (422, PermanentError),
    (429, TransientError),
    (500, TransientError),
    (501, PermanentError),
    (502, TransientError),
    (503, TransientError),
    (504, TransientError),
]

WIRE_RESPONSE: dict[str, Any] = {
    "id": "resp_1",
    "object": "response",
    "created_at": 0,
    "status": "completed",
    "model": "gpt-6.2-sol-2026-11-20",
    "output": [
        {"type": "reasoning", "id": "rs_1", "summary": []},
        {
            "type": "message",
            "id": "msg_1",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": '{"ok": true}', "annotations": []}],
        },
    ],
    "parallel_tool_calls": True,
    "tool_choice": "auto",
    "tools": [],
    "usage": {
        "input_tokens": 712,
        "input_tokens_details": {"cached_tokens": 0},
        "output_tokens": 214,
        "output_tokens_details": {"reasoning_tokens": 64},
        "total_tokens": 926,
    },
}


def _sdk_over(handler: Any) -> OpenAILLM:
    """A real SDK client whose HTTP layer is ``handler``: no network, real SDK parsing."""
    http_client = httpx2.Client(transport=httpx2.MockTransport(handler))
    client = openai.OpenAI(api_key="test-key", max_retries=0, http_client=http_client)
    return OpenAILLM(client, model="gpt-6.2-sol")


def _status_handler(status: int) -> Any:
    def handler(request: httpx2.Request) -> httpx2.Response:
        error = {"error": {"type": "api_error", "code": None, "message": "simulated"}}
        return httpx2.Response(status, json=error, request=request)

    return handler


class _RecordingHandler:
    """Answers every request with ``WIRE_RESPONSE`` and keeps what the SDK sent."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.paths: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        self.paths.append(request.url.path)
        return httpx2.Response(200, json=WIRE_RESPONSE, request=request)


def _read_timeout(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ReadTimeout("simulated read timeout", request=request)


def test_openai_complete_real_sdk_parses_wire_response() -> None:
    adapter = _sdk_over(_RecordingHandler())

    assert adapter.complete(REQUEST) == LLMResponse(
        content='{"ok": true}',
        input_tokens=712,
        output_tokens=214,
        model="gpt-6.2-sol-2026-11-20",
    )


def test_openai_complete_real_sdk_posts_to_the_responses_endpoint() -> None:
    handler = _RecordingHandler()

    _sdk_over(handler).complete(REQUEST)

    assert handler.paths == ["/v1/responses"]


def test_openai_complete_real_sdk_sends_reasoning_effort_and_strict_schema() -> None:
    handler = _RecordingHandler()

    _sdk_over(handler).complete(REQUEST)

    assert handler.bodies[0]["reasoning"] == {"effort": "low"}
    assert handler.bodies[0]["text"]["format"]["strict"] is True
    assert handler.bodies[0]["store"] is False


@pytest.mark.parametrize(
    ("status", "expected"),
    STATUS_CLASSIFICATION,
    ids=[str(status) for status, _ in STATUS_CLASSIFICATION],
)
def test_openai_complete_http_status_from_real_sdk_maps_to_expected_error(
    status: int, expected: type[Exception]
) -> None:
    with pytest.raises(expected):
        _sdk_over(_status_handler(status)).complete(REQUEST)


def test_openai_complete_real_sdk_read_timeout_raises_transient_error() -> None:
    with pytest.raises(TransientError, match="APITimeoutError"):
        _sdk_over(_read_timeout).complete(REQUEST)

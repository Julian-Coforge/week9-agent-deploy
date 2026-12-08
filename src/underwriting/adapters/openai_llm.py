"""OpenAI adapter: the only module that imports the OpenAI SDK.

It turns an ``LLMRequest`` into one Responses API call with a strict JSON-schema
output format and turns the response into our own ``LLMResponse``, so no SDK
type crosses into the core. SDK errors are mapped onto the pipeline's
transient/permanent taxonomy here, once.
"""

from typing import Literal

import openai
from openai.types.responses import Response
from openai.types.shared_params import Reasoning

from underwriting.domain.errors import PermanentError, ProviderUnavailableError, TransientError
from underwriting.ports import LLMRequest, LLMResponse

# The SDK also accepts "none", which GPT-6.2 Sol rejects (PLAN.md D15).
Effort = Literal["minimal", "low", "medium", "high", "xhigh", "max"]

# The Responses API requires a name for a JSON-schema format. It is a label only.
OUTPUT_FORMAT_NAME = "agent_output"

# Retryable by our own policy (M7): the request may succeed on another attempt.
# Classified by HTTP status, then by type. Every SDK error class must have an expected
# category in the adapter tests, so a new class fails the build until classified.
_TRANSIENT_STATUSES = frozenset({408, 409, 429})  # request timeout, conflict, rate limit
# A 501 means the endpoint does not exist, so retrying cannot help.
_PERMANENT_SERVER_STATUSES = frozenset({501})
# Our key or account cannot use OpenAI at all: a rejected key, billing, no permission.
# Retrying cannot help, but another provider can still answer.
_PROVIDER_UNAVAILABLE_STATUSES = frozenset({401, 402, 403})
# OpenAI reports a spent budget as a 429 with this code. It does not clear within our
# backoff window, so it is not a rate limit worth retrying.
_PROVIDER_UNAVAILABLE_CODES = frozenset({"insufficient_quota"})


def _classify_status(status: int, code: str | None) -> type[TransientError] | type[PermanentError]:
    if status in _PROVIDER_UNAVAILABLE_STATUSES or code in _PROVIDER_UNAVAILABLE_CODES:
        return ProviderUnavailableError
    if status in _PERMANENT_SERVER_STATUSES:
        return PermanentError
    if status in _TRANSIENT_STATUSES or status >= 500:
        return TransientError
    return PermanentError


def classify_sdk_error(error: Exception) -> type[TransientError] | type[PermanentError]:
    """Map any OpenAI SDK exception onto the pipeline's error taxonomy.

    Anything not known to be worth retrying is permanent, so no SDK error can
    escape the retry policy unclassified and make the orchestrator raise. A
    permanent error that rules out the whole provider is ``ProviderUnavailableError``.
    """
    if isinstance(error, openai.APIStatusError):
        return _classify_status(error.status_code, error.code)
    if isinstance(error, openai.APIConnectionError):  # includes APITimeoutError
        return TransientError
    return PermanentError


def _refused(response: Response) -> bool:
    return any(
        part.type == "refusal"
        for item in response.output
        if item.type == "message"
        for part in item.content
    )


class OpenAILLM:
    """``LLMClient`` backed by the OpenAI Responses API.

    The client should be built with ``max_retries=0``: retries belong to the
    pipeline's retry policy so that every attempt is visible in the trace.
    ``store=False`` because application text is personal data: OpenAI must not
    keep the request for later retrieval.
    """

    def __init__(self, client: openai.OpenAI, model: str, effort: Effort = "low") -> None:
        self._client = client
        self._model = model
        self._effort: Effort = effort

    def complete(self, request: LLMRequest) -> LLMResponse:
        reasoning: Reasoning = {"effort": self._effort}
        try:
            response = self._client.responses.create(
                model=self._model,
                instructions=request.system,
                input=request.user,
                max_output_tokens=request.max_tokens,
                reasoning=reasoning,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": OUTPUT_FORMAT_NAME,
                        "schema": request.output_schema,
                        "strict": True,
                    }
                },
                store=False,
            )
        except openai.OpenAIError as error:
            raise classify_sdk_error(error)(f"{type(error).__name__}: {error}") from error

        if _refused(response):
            raise PermanentError("model refused the request")
        if response.status == "incomplete":
            reason = response.incomplete_details and response.incomplete_details.reason
            if reason == "max_output_tokens":
                raise PermanentError(f"output hit max_tokens={request.max_tokens}")
            raise PermanentError(f"model response was incomplete: {reason}")
        if response.status != "completed":
            raise TransientError(f"model response ended with status {response.status}")
        if not response.output_text:
            raise TransientError("model response had no output text")
        if response.usage is None:
            # Without token counts the call cannot be priced, and an unpriced call must fail.
            raise TransientError("model response had no usage")

        return LLMResponse(
            content=response.output_text,
            input_tokens=response.usage.input_tokens,
            # Includes reasoning tokens: this is the count OpenAI bills as output.
            output_tokens=response.usage.output_tokens,
            model=response.model,
        )


def build_openai_llm(
    model: str, timeout_seconds: float, effort: Effort = "low"
) -> OpenAILLM:  # pragma: no cover - builds a real SDK client from the real key
    """The production ``OpenAILLM``: SDK retries off, one bounded timeout per request.

    The SDK reads ``OPENAI_API_KEY`` itself. Retries belong to the pipeline's policy.
    """
    client = openai.OpenAI(max_retries=0, timeout=timeout_seconds)
    return OpenAILLM(client, model=model, effort=effort)

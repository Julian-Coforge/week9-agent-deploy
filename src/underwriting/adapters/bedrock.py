"""Bedrock adapter: the only module that imports boto3 or botocore.

It turns an ``LLMRequest`` into one ``bedrock-runtime`` Converse call with a strict JSON-schema
output format and turns the response into our own ``LLMResponse``, so no SDK type crosses into
the core. SDK errors and stop reasons are mapped onto the pipeline's transient/permanent
taxonomy here, once (M6, PLAN.md D12, D15).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeGuard, get_args

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConfigNotFound,
    ConfigParseError,
    ConnectionError,
    CredentialRetrievalError,
    HTTPClientError,
    InfiniteLoopConfigError,
    LoginError,
    MetadataRetrievalError,
    NoAuthTokenError,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
    RefreshWithMFAUnsupportedError,
    SSOError,
    TokenRetrievalError,
    UnknownCredentialError,
)

from underwriting.domain.errors import PermanentError, ProviderUnavailableError, TransientError
from underwriting.ports import LLMRequest, LLMResponse

if TYPE_CHECKING:
    # Type stubs are dev dependencies only, so the image never imports them.
    from types_boto3_bedrock_runtime.client import BedrockRuntimeClient
    from types_boto3_bedrock_runtime.type_defs import ConverseResponseTypeDef

# The US inference profile: Bedrock serves GPT-6.2 Sol on bedrock-runtime only through a
# profile, and this one keeps data in the US (PLAN.md D12).
DEFAULT_BEDROCK_MODEL_ID = "us.openai.gpt-6.2-sol"
DEFAULT_REGION = "us-east-1"
DEFAULT_EFFORT = "low"

Effort = Literal["low", "medium", "high", "xhigh", "max"]

# Converse requires a name for a JSON-schema format. It is a label only.
OUTPUT_FORMAT_NAME = "agent_output"

ErrorCategory = type[TransientError] | type[PermanentError]

# Converse error codes, from the pinned service model and AWS's retry guidance. The adapter
# tests list every error the service model declares for Converse, so a new one fails the
# build until it is classified here.
_CATEGORY_BY_CODE: Mapping[str, ErrorCategory] = {
    # AWS guidance: retry these. The same request can succeed shortly.
    "ThrottlingException": TransientError,
    "ModelNotReadyException": TransientError,
    "ModelTimeoutException": TransientError,
    "ServiceUnavailableException": TransientError,
    "InternalServerException": TransientError,
    # Our identity cannot call Bedrock at all: no permission, no Marketplace subscription, or
    # credentials AWS rejects. Retrying cannot help, but another provider can still answer.
    "AccessDeniedException": ProviderUnavailableError,
    "ExpiredTokenException": ProviderUnavailableError,
    "UnrecognizedClientException": ProviderUnavailableError,
    "InvalidSignatureException": ProviderUnavailableError,
    # The request must change. A 424 means the model failed on this request, and AWS does not
    # list it as worth retrying.
    "ValidationException": PermanentError,
    "ResourceNotFoundException": PermanentError,
    "ModelErrorException": PermanentError,
}
# An unknown code is classified by its HTTP status, as the OpenAI adapter does.
_FORBIDDEN = 403
_TRANSIENT_STATUSES = frozenset({408, 429})  # request timeout, rate limit
_FIRST_SERVER_ERROR = 500

# botocore errors raised before any HTTP status exists. A missing or unusable credential or
# profile rules out the provider. A failed connection or a timeout is worth another attempt.
_PROVIDER_UNAVAILABLE_TYPES = (
    NoCredentialsError,
    PartialCredentialsError,
    CredentialRetrievalError,
    UnknownCredentialError,
    MetadataRetrievalError,
    RefreshWithMFAUnsupportedError,
    NoAuthTokenError,
    TokenRetrievalError,
    SSOError,
    LoginError,
    ProfileNotFound,
    ConfigNotFound,
    ConfigParseError,
    InfiniteLoopConfigError,
)
_TRANSIENT_TYPES = (ConnectionError, HTTPClientError)

# Stop reasons other than end_turn mean the text is not a whole answer. Only a malformed
# output is worth another attempt; every other reason is permanent.
_COMPLETE = "end_turn"
_TRUNCATED = "max_tokens"
_RETRYABLE_STOP_REASONS = frozenset({"malformed_model_output"})


def _classify_status(status: int) -> ErrorCategory:
    if status == _FORBIDDEN:
        return ProviderUnavailableError
    if status in _TRANSIENT_STATUSES or status >= _FIRST_SERVER_ERROR:
        return TransientError
    return PermanentError


def _classify_client_error(error: ClientError) -> ErrorCategory:
    code = error.response.get("Error", {}).get("Code", "")
    if code in _CATEGORY_BY_CODE:
        return _CATEGORY_BY_CODE[code]
    return _classify_status(error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))


def classify_sdk_error(error: Exception) -> ErrorCategory:
    """Map any boto3 or botocore exception onto the pipeline's error taxonomy.

    Anything not known to be worth retrying is permanent, so no SDK error can escape the
    retry policy unclassified. A permanent error that rules out the whole provider is
    ``ProviderUnavailableError``.
    """
    if isinstance(error, ClientError):
        return _classify_client_error(error)
    if isinstance(error, _PROVIDER_UNAVAILABLE_TYPES):
        return ProviderUnavailableError
    if isinstance(error, _TRANSIENT_TYPES):
        return TransientError
    return PermanentError


def bedrock_client_config(timeout_seconds: float) -> Config:
    """botocore retries off and one bounded timeout per request.

    Retries belong to the pipeline's retry policy (M7), so every attempt is visible in the
    trace. ``total_max_attempts`` counts the first attempt, so 1 means no retry.
    """
    return Config(
        retries={"total_max_attempts": 1, "mode": "standard"},
        connect_timeout=timeout_seconds,
        read_timeout=timeout_seconds,
    )


def _is_effort(value: str) -> TypeGuard[Effort]:
    return value in get_args(Effort)


@dataclass(frozen=True, slots=True)
class BedrockSettings:
    model_id: str
    region: str
    effort: Effort


def bedrock_settings(env: Mapping[str, str]) -> BedrockSettings:
    """The Bedrock backend's settings from the environment, defaults for blank values.

    ``.env.example`` leaves values blank and dotenv reads a blank value as ``""``, so blank
    means unset. The region is read here and passed to boto3 explicitly, so the call does
    not depend on which region variable boto3 reads. An effort Bedrock does not accept fails
    here, before any call.
    """
    effort = env.get("UNDERWRITING_EFFORT") or DEFAULT_EFFORT
    if not _is_effort(effort):
        allowed = ", ".join(get_args(Effort))
        raise ValueError(f"UNDERWRITING_EFFORT {effort!r} is not one of: {allowed}")
    return BedrockSettings(
        model_id=env.get("UW_BEDROCK_MODEL_ID") or DEFAULT_BEDROCK_MODEL_ID,
        region=env.get("AWS_REGION") or DEFAULT_REGION,
        effort=effort,
    )


def _output_text(response: ConverseResponseTypeDef) -> str:
    # Reasoning arrives in its own reasoningContent blocks; only text blocks are the answer.
    content = response.get("output", {}).get("message", {}).get("content", [])
    return "".join(block["text"] for block in content if "text" in block)


def _raise_for_stop_reason(stop_reason: str, max_tokens: int) -> None:
    if stop_reason == _COMPLETE:
        return
    if stop_reason == _TRUNCATED:
        raise PermanentError(f"output hit max_tokens={max_tokens}")
    category = TransientError if stop_reason in _RETRYABLE_STOP_REASONS else PermanentError
    raise category(f"model stopped with stop reason {stop_reason!r}")


class BedrockLLM:
    """``LLMClient`` backed by the Bedrock Converse API.

    The client should be built with ``bedrock_client_config``: retries belong to the
    pipeline's retry policy so that every attempt is visible in the trace.
    """

    def __init__(self, client: BedrockRuntimeClient, model_id: str, effort: Effort = "low") -> None:
        self._client = client
        self._model_id = model_id
        self._effort: Effort = effort

    def _request_fields(self) -> dict[str, Any]:
        return {
            # INFERRED: the model card documents reasoning.summary here; effort is its
            # sibling, as in the Responses API. Only the slow test proves Bedrock accepts it.
            "reasoning": {"effort": self._effort},
            # Documented as required for JSON-schema output on Converse for this model.
            "text": {"format": {"strict": True}},
        }

    def complete(self, request: LLMRequest) -> LLMResponse:
        try:
            response = self._client.converse(
                modelId=self._model_id,
                system=[{"text": request.system}],
                messages=[{"role": "user", "content": [{"text": request.user}]}],
                inferenceConfig={"maxTokens": request.max_tokens},
                outputConfig={
                    "textFormat": {
                        "type": "json_schema",
                        "structure": {
                            "jsonSchema": {
                                "name": OUTPUT_FORMAT_NAME,
                                # Converse takes the schema as a JSON string, not an object.
                                "schema": json.dumps(request.output_schema),
                            }
                        },
                    }
                },
                additionalModelRequestFields=self._request_fields(),
            )
        except (BotoCoreError, ClientError) as error:
            raise classify_sdk_error(error)(f"{type(error).__name__}: {error}") from error

        # The response is external data: the stub types say every field is present, the wire
        # does not promise it. It is checked here and nowhere else.
        _raise_for_stop_reason(response.get("stopReason", ""), request.max_tokens)
        text = _output_text(response)
        if not text:
            raise TransientError("model response had no output text")
        if "usage" not in response:
            # Without token counts the call cannot be priced, and an unpriced call must fail.
            raise TransientError("model response had no usage")
        usage = response["usage"]

        return LLMResponse(
            content=text,
            input_tokens=usage["inputTokens"],
            # Assumed to include reasoning tokens, as on the OpenAI API. Not verified on
            # Converse until the real call runs.
            output_tokens=usage["outputTokens"],
            # Converse echoes no model id, so report the one this adapter called.
            model=self._model_id,
        )


def build_bedrock_llm(
    settings: BedrockSettings, timeout_seconds: float
) -> BedrockLLM:  # pragma: no cover - builds a real client, which resolves real AWS credentials
    """The production ``BedrockLLM`` from the default credential chain.

    boto3 reads ``AWS_PROFILE`` itself locally; on ECS the task role supplies credentials.
    """
    # types-boto3 is installed for bedrock-runtime only, so its overloads for every other
    # service return Unknown and pyright strict reports the function as partially unknown.
    client = boto3.client(  # pyright: ignore[reportUnknownMemberType]
        "bedrock-runtime",
        region_name=settings.region,
        config=bedrock_client_config(timeout_seconds),
    )
    return BedrockLLM(client, model_id=settings.model_id, effort=settings.effort)

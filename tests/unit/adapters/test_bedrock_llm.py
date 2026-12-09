"""Bedrock adapter against a real boto3 client: no network, no real credentials.

Most tests answer through ``botocore.stub.Stubber``. Stubber answers before the request is
sent, so it skips botocore's retry handler and its own response validation rejects a
response with fields missing. The tests that need either answer at the transport instead
(``before-send``), so the SDK's signing, parsing and retry code all run (test-isolation
rule 10).
"""

import inspect
import json
import string
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import botocore.exceptions
import botocore.session
import pytest
from botocore.awsrequest import AWSPreparedRequest, AWSResponse, HTTPHeaders
from botocore.credentials import CredentialResolver
from botocore.exceptions import BotoCoreError, ClientError, ReadTimeoutError
from botocore.stub import Stubber

from underwriting.adapters.bedrock import (
    DEFAULT_BEDROCK_MODEL_ID,
    BedrockLLM,
    BedrockSettings,
    bedrock_client_config,
    bedrock_settings,
    classify_sdk_error,
)
from underwriting.domain.errors import PermanentError, ProviderUnavailableError, TransientError
from underwriting.ports import LLMRequest, LLMResponse

T, P, U = TransientError, PermanentError, ProviderUnavailableError

MODEL_ID = "us.openai.gpt-6.2-sol"
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}
REQUEST = LLMRequest(
    system="system prompt",
    user="user prompt",
    output_schema=SCHEMA,
    prompt_version="intake_v1",
    max_tokens=4096,
)
TEXT = '{"ok": true}'
REASONING_BLOCK: dict[str, Any] = {"reasoningContent": {"reasoningText": {"text": "thinking"}}}
# 214 output tokens include the reasoning tokens: Bedrock bills them as output.
USAGE: dict[str, int] = {"inputTokens": 712, "outputTokens": 214, "totalTokens": 926}


def _converse_response(
    content: list[dict[str, Any]] | None = None, stop_reason: str = "end_turn"
) -> dict[str, Any]:
    return {
        "output": {"message": {"role": "assistant", "content": content or [{"text": TEXT}]}},
        "stopReason": stop_reason,
        "usage": USAGE,
        "metrics": {"latencyMs": 900},
    }


# One session for the module: it caches the service model it loads from disk. Each test
# still builds its own client.
SESSION = botocore.session.Session()


def _client() -> Any:
    """A real bedrock-runtime client with dummy keys, so no credential chain is read."""
    return SESSION.create_client(
        "bedrock-runtime",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
        config=bedrock_client_config(timeout_seconds=60.0),
    )


def _record_params(client: Any) -> list[dict[str, Any]]:
    """Keeps the parameters each Converse call was made with, after the SDK accepted them."""
    sent: list[dict[str, Any]] = []

    def record(params: dict[str, Any], **_: Any) -> None:
        sent.append(dict(params))

    client.meta.events.register("provide-client-params.bedrock-runtime.Converse", record)
    return sent


def _complete_stubbed(response: dict[str, Any]) -> LLMResponse:
    client = _client()
    stubber = Stubber(client)
    stubber.add_response("converse", response)
    with stubber:
        return BedrockLLM(client, model_id=MODEL_ID).complete(REQUEST)


def _complete_with_client_error(code: str, status: int) -> LLMResponse:
    client = _client()
    stubber = Stubber(client)
    stubber.add_client_error("converse", service_error_code=code, http_status_code=status)
    with stubber:
        return BedrockLLM(client, model_id=MODEL_ID).complete(REQUEST)


class _RawBody:
    """The streaming body botocore reads an HTTP response from."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def stream(self, **_: Any) -> Iterator[bytes]:
        yield self._body


class _Transport:
    """Answers every Converse request with one HTTP response and counts the attempts.

    Registered on ``before-send``, so it stands in for the network: the request has been
    built and signed, and botocore parses the response and runs its retry handler.
    """

    def __init__(self, status: int, body: dict[str, Any], error_type: str = "") -> None:
        self._status = status
        self._body = json.dumps(body).encode()
        # Bedrock names the error in this header; botocore reads the code from it.
        self._headers = HTTPHeaders()
        self._headers["Content-Type"] = "application/json"
        self._headers["x-amzn-ErrorType"] = error_type
        self.attempts = 0

    def __call__(self, request: AWSPreparedRequest, **_: Any) -> AWSResponse:
        self.attempts += 1
        return AWSResponse(request.url, self._status, self._headers, _RawBody(self._body))


def _read_timeout(request: AWSPreparedRequest, **_: Any) -> None:
    raise ReadTimeoutError(endpoint_url=request.url)


def _over_transport(handler: Any) -> BedrockLLM:
    client = _client()
    client.meta.events.register("before-send.bedrock-runtime.Converse", handler)
    return BedrockLLM(client, model_id=MODEL_ID)


def _client_without_credentials(tmp_path: Path) -> Any:
    """A real client whose credential chain is empty and whose config file does not exist."""
    session = botocore.session.Session()
    session.set_config_variable("config_file", str(tmp_path / "no-config"))
    session.register_component("credential_provider", CredentialResolver([]))
    return session.create_client(
        "bedrock-runtime", region_name="us-east-1", config=bedrock_client_config(60.0)
    )


# ---------- request mapping ----------
def test_bedrock_complete_maps_request_to_converse_payload() -> None:
    client = _client()
    sent = _record_params(client)
    stubber = Stubber(client)
    stubber.add_response("converse", _converse_response())

    with stubber:
        BedrockLLM(client, model_id=MODEL_ID).complete(REQUEST)

    assert sent == [
        {
            "modelId": MODEL_ID,
            "system": [{"text": "system prompt"}],
            "messages": [{"role": "user", "content": [{"text": "user prompt"}]}],
            "inferenceConfig": {"maxTokens": 4096},
            "outputConfig": {
                "textFormat": {
                    "type": "json_schema",
                    "structure": {
                        "jsonSchema": {"name": "agent_output", "schema": json.dumps(SCHEMA)}
                    },
                }
            },
            "additionalModelRequestFields": {
                "reasoning": {"effort": "low"},
                "text": {"format": {"strict": True}},
            },
        }
    ]


def test_bedrock_complete_sends_configured_effort() -> None:
    client = _client()
    sent = _record_params(client)
    stubber = Stubber(client)
    stubber.add_response("converse", _converse_response())

    with stubber:
        BedrockLLM(client, model_id=MODEL_ID, effort="high").complete(REQUEST)

    assert sent[0]["additionalModelRequestFields"]["reasoning"] == {"effort": "high"}


# ---------- response parsing ----------
def test_bedrock_complete_parses_converse_response() -> None:
    assert _complete_stubbed(_converse_response()) == LLMResponse(
        content=TEXT, input_tokens=712, output_tokens=214, model=MODEL_ID
    )


def test_bedrock_complete_reports_token_usage() -> None:
    response = _complete_stubbed(_converse_response())

    assert (response.input_tokens, response.output_tokens) == (712, 214)


def test_bedrock_complete_ignores_reasoning_blocks() -> None:
    response = _complete_stubbed(_converse_response([REASONING_BLOCK, {"text": TEXT}]))

    assert response.content == TEXT


def test_bedrock_complete_without_output_text_raises_transient_error() -> None:
    with pytest.raises(TransientError, match="no output text"):
        _complete_stubbed(_converse_response([REASONING_BLOCK]))


def test_bedrock_complete_without_usage_raises_transient_error() -> None:
    # A response with no token counts cannot be priced, and an unpriced call must not pass.
    # Stubber rejects a response without usage, so this one comes over the transport.
    body = {key: value for key, value in _converse_response().items() if key != "usage"}

    with pytest.raises(TransientError, match="no usage"):
        _over_transport(_Transport(200, body)).complete(REQUEST)


# ---------- stop reasons ----------
# Every stop reason the pinned service model declares for Converse, with the category we
# expect. end_turn is the only one that returns. A reason missing here fails the build.
EXPECTED_STOP_REASONS: dict[str, type[Exception] | None] = {
    "end_turn": None,
    "max_tokens": P,
    "malformed_model_output": T,
    "tool_use": P,
    "stop_sequence": P,
    "guardrail_intervened": P,
    "content_filtered": P,
    "malformed_tool_use": P,
    "model_context_window_exceeded": P,
}
FAILING_STOP_REASONS = {
    reason: category for reason, category in EXPECTED_STOP_REASONS.items() if category is not None
}


def _declared_stop_reasons() -> set[str]:
    output_shape: Any = _client().meta.service_model.operation_model("Converse").output_shape
    return set(output_shape.members["stopReason"].enum)


def test_every_converse_stop_reason_has_an_expected_category() -> None:
    assert _declared_stop_reasons() == EXPECTED_STOP_REASONS.keys()


def test_bedrock_complete_when_output_hits_token_limit_raises_permanent_error() -> None:
    with pytest.raises(PermanentError, match="max_tokens=4096"):
        _complete_stubbed(_converse_response(stop_reason="max_tokens"))


@pytest.mark.parametrize(
    ("reason", "expected"),
    sorted(FAILING_STOP_REASONS.items()),
    ids=sorted(FAILING_STOP_REASONS),
)
def test_bedrock_complete_with_stop_reason_other_than_end_turn_raises_expected_error(
    reason: str, expected: type[Exception]
) -> None:
    with pytest.raises(expected, match=reason):
        _complete_stubbed(_converse_response(stop_reason=reason))


# ---------- errors through the real client ----------
def test_bedrock_complete_with_throttling_error_raises_transient_error() -> None:
    # One attempt only: with botocore retries on, the transport would see three.
    transport = _Transport(429, {"message": "slow down"}, error_type="ThrottlingException")

    with pytest.raises(TransientError, match="ThrottlingException"):
        _over_transport(transport).complete(REQUEST)

    assert transport.attempts == 1


def test_bedrock_complete_with_access_denied_raises_provider_unavailable_error() -> None:
    with pytest.raises(ProviderUnavailableError, match="AccessDeniedException"):
        _complete_with_client_error("AccessDeniedException", 403)


def test_bedrock_complete_with_validation_error_raises_permanent_error() -> None:
    with pytest.raises(PermanentError) as caught:
        _complete_with_client_error("ValidationException", 400)

    assert type(caught.value) is PermanentError


def test_bedrock_complete_without_credentials_raises_provider_unavailable_error(
    tmp_path: Path,
) -> None:
    client = _client_without_credentials(tmp_path)

    with pytest.raises(ProviderUnavailableError, match="NoCredentialsError"):
        BedrockLLM(client, model_id=MODEL_ID).complete(REQUEST)


def test_bedrock_complete_when_read_times_out_raises_transient_error() -> None:
    with pytest.raises(TransientError, match="ReadTimeoutError"):
        _over_transport(_read_timeout).complete(REQUEST)


# ---------- every error Converse declares has a reviewed category ----------
EXPECTED_CONVERSE_ERRORS: dict[str, type[Exception]] = {
    # AWS guidance: retry these
    "ThrottlingException": T,
    "ModelNotReadyException": T,
    "ModelTimeoutException": T,
    "ServiceUnavailableException": T,
    "InternalServerException": T,
    # no permission or no Marketplace subscription: the provider is ruled out
    "AccessDeniedException": U,
    # the request must change; a model error on this request is not known to clear
    "ValidationException": P,
    "ResourceNotFoundException": P,
    "ModelErrorException": P,
}


def _converse_error_shapes() -> dict[str, int]:
    """Each error the pinned service model declares for Converse, with its HTTP status."""
    operation: Any = _client().meta.service_model.operation_model("Converse")
    return {
        shape.name: shape.metadata["error"]["httpStatusCode"] for shape in operation.error_shapes
    }


def _client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code},
            "ResponseMetadata": {
                "RequestId": "",
                "HostId": "",
                "HTTPStatusCode": status,
                "HTTPHeaders": {},
                "RetryAttempts": 0,
            },
        },
        "Converse",
    )


def test_every_converse_error_has_an_expected_classification() -> None:
    unclassified = _converse_error_shapes().keys() - EXPECTED_CONVERSE_ERRORS.keys()

    assert unclassified == set()


def test_expected_converse_classifications_name_only_declared_errors() -> None:
    unknown = EXPECTED_CONVERSE_ERRORS.keys() - _converse_error_shapes().keys()

    assert unknown == set()


@pytest.mark.parametrize(
    ("code", "expected"),
    sorted(EXPECTED_CONVERSE_ERRORS.items()),
    ids=sorted(EXPECTED_CONVERSE_ERRORS),
)
def test_classify_sdk_error_maps_converse_error_to_expected_category(
    code: str, expected: type[Exception]
) -> None:
    error = _client_error(code, _converse_error_shapes()[code])

    assert classify_sdk_error(error) is expected


# Credential errors AWS returns for any operation, so the Converse model does not list them.
@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("ExpiredTokenException", 400),
        ("UnrecognizedClientException", 403),
        ("InvalidSignatureException", 403),
    ],
    ids=["expired-token", "unrecognized-client", "invalid-signature"],
)
def test_classify_sdk_error_rejected_credentials_mean_provider_unavailable(
    code: str, status: int
) -> None:
    assert classify_sdk_error(_client_error(code, status)) is ProviderUnavailableError


# A code we have not classified falls back to its HTTP status.
@pytest.mark.parametrize(
    ("status", "expected"),
    [(400, P), (403, U), (404, P), (408, T), (429, T), (500, T), (503, T)],
    ids=["400", "403", "404", "408", "429", "500", "503"],
)
def test_classify_sdk_error_unknown_code_is_classified_by_status(
    status: int, expected: type[Exception]
) -> None:
    assert classify_sdk_error(_client_error("SomethingNewException", status)) is expected


# ---------- every botocore error class has a reviewed classification ----------
# Every public class in botocore.exceptions that the adapter catches. A class missing here
# fails the build, so a botocore upgrade cannot add an error nobody has classified.
EXPECTED_BOTOCORE_ERRORS: dict[str, type[Exception]] = {
    # U: no usable credential or profile, so this provider cannot be called at all
    **dict.fromkeys(
        [
            "ConfigNotFound",
            "ConfigParseError",
            "CredentialRetrievalError",
            "InfiniteLoopConfigError",
            "LoginAuthorizationCodeError",
            "LoginError",
            "LoginInsufficientPermissions",
            "LoginRefreshRequired",
            "LoginTokenLoadError",
            "MetadataRetrievalError",
            "NoAuthTokenError",
            "NoCredentialsError",
            "PartialCredentialsError",
            "ProfileNotFound",
            "RefreshWithMFAUnsupportedError",
            "SSOError",
            "SSOTokenLoadError",
            "TokenRetrievalError",
            "UnauthorizedSSOTokenError",
            "UnknownCredentialError",
        ],
        U,
    ),
    # T: the connection failed or timed out, so another attempt can succeed
    **dict.fromkeys(
        [
            "ConnectTimeoutError",
            "ConnectionClosedError",
            "ConnectionError",
            "EndpointConnectionError",
            "HTTPClientError",
            "ProxyConnectionError",
            "ReadTimeoutError",
            "ResponseStreamingError",
            "SSLError",
        ],
        T,
    ),
    # ClientError and its streaming subclass are classified by code, then status. The helper
    # builds them with an unknown code and HTTP 500.
    "ClientError": T,
    "EventStreamError": T,
    # P: configuration, validation and SDK-internal errors. The request or setup must change.
    **dict.fromkeys(
        [
            "AliasConflictParameterError",
            "ApiVersionNotFoundError",
            "AwsChunkedWrapperError",
            "BaseEndpointResolverError",
            "BotoCoreError",
            "CapacityNotAvailableError",
            "ChecksumError",
            "DataNotFoundError",
            "EndpointProviderError",
            "EndpointResolutionError",
            "EndpointVariantError",
            "FlexibleChecksumError",
            "IncompleteReadError",
            "InvalidChecksumConfigError",
            "InvalidConfigError",
            "InvalidDNSNameError",
            "InvalidDefaultsMode",
            "InvalidEndpointConfigurationError",
            "InvalidEndpointDiscoveryConfigurationError",
            "InvalidExpressionError",
            "InvalidHostLabelError",
            "InvalidIMDSEndpointError",
            "InvalidIMDSEndpointModeError",
            "InvalidMaxRetryAttemptsError",
            "InvalidProxiesConfigError",
            "InvalidRegionError",
            "InvalidRetryConfigurationError",
            "InvalidRetryModeError",
            "InvalidS3AddressingStyleError",
            "InvalidS3UsEast1RegionalEndpointConfigError",
            "InvalidSTSRegionalEndpointsConfigError",
            "MD5UnavailableError",
            "MissingDependencyException",
            "MissingParametersError",
            "NoRegionError",
            "OperationNotPageableError",
            "PaginationError",
            "ParamValidationError",
            "RangeError",
            "ServiceNotInRegionError",
            "StubAssertionError",
            "StubResponseError",
            "UnStubbedResponseError",
            "UnknownClientMethodError",
            "UnknownEndpointError",
            "UnknownEndpointResolutionBuiltInName",
            "UnknownFIPSEndpointError",
            "UnknownKeyError",
            "UnknownParameterError",
            "UnknownRegionError",
            "UnknownServiceError",
            "UnknownServiceStyle",
            "UnknownSignatureVersionError",
            "UnknownTokenProviderError",
            "UnseekableStreamError",
            "UnsupportedOutpostResourceError",
            "UnsupportedS3AccesspointConfigurationError",
            "UnsupportedS3ArnError",
            "UnsupportedS3ConfigurationError",
            "UnsupportedS3ControlArnError",
            "UnsupportedS3ControlConfigurationError",
            "UnsupportedServiceProtocolsError",
            "UnsupportedSignatureVersionError",
            "ValidationError",
            "WaiterConfigError",
            "WaiterError",
        ],
        P,
    ),
}

BOTOCORE_ERROR_NAMES = {
    name
    for name, value in list(vars(botocore.exceptions).items())
    if isinstance(value, type)
    and issubclass(value, (BotoCoreError, ClientError))
    and not name.startswith("_")
}


def _required_arguments(error_class: Any) -> set[str]:
    parameters = inspect.signature(error_class).parameters.values()
    named = (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    return {p.name for p in parameters if p.kind in named and p.default is p.empty}


def _botocore_error(error_class: Any) -> Exception:
    """Build any botocore error, whatever its constructor needs.

    BotoCoreError formats ``fmt`` with its keyword arguments, so every field in ``fmt`` and
    every required constructor argument gets a value.
    """
    if issubclass(error_class, ClientError):
        client_error: Exception = error_class(
            _client_error("SomethingNewException", 500).response, "Converse"
        )
        return client_error
    fields = {name for _, name, _, _ in string.Formatter().parse(error_class.fmt) if name}
    error: Exception = error_class(**dict.fromkeys(fields | _required_arguments(error_class), "x"))
    return error


def test_every_botocore_error_class_has_an_expected_classification() -> None:
    unclassified = BOTOCORE_ERROR_NAMES - EXPECTED_BOTOCORE_ERRORS.keys()

    assert unclassified == set()


def test_expected_botocore_classifications_name_only_real_errors() -> None:
    unknown = EXPECTED_BOTOCORE_ERRORS.keys() - BOTOCORE_ERROR_NAMES

    assert unknown == set()


@pytest.mark.parametrize(
    ("name", "expected"),
    sorted(EXPECTED_BOTOCORE_ERRORS.items()),
    ids=sorted(EXPECTED_BOTOCORE_ERRORS),
)
def test_classify_sdk_error_maps_botocore_error_to_expected_category(
    name: str, expected: type[Exception]
) -> None:
    error = _botocore_error(getattr(botocore.exceptions, name))

    assert classify_sdk_error(error) is expected


# ---------- client config ----------
def test_bedrock_client_config_turns_botocore_retries_off() -> None:
    config: Any = bedrock_client_config(timeout_seconds=120.0)

    assert config.retries == {"total_max_attempts": 1, "mode": "standard"}


def test_bedrock_client_config_bounds_connect_and_read_time() -> None:
    config: Any = bedrock_client_config(timeout_seconds=120.0)

    assert (config.connect_timeout, config.read_timeout) == (120.0, 120.0)


# ---------- settings from the environment ----------
def test_bedrock_settings_with_empty_env_uses_us_profile_in_us_east_1_at_low_effort() -> None:
    assert bedrock_settings({}) == BedrockSettings(
        model_id="us.openai.gpt-6.2-sol", region="us-east-1", effort="low"
    )


def test_bedrock_settings_with_blank_values_uses_defaults() -> None:
    # .env.example leaves these blank, and dotenv reads a blank value as "".
    env = {"UW_BEDROCK_MODEL_ID": "", "AWS_REGION": "", "UNDERWRITING_EFFORT": ""}

    assert bedrock_settings(env) == bedrock_settings({})


def test_bedrock_settings_with_values_set_uses_them() -> None:
    env = {"UW_BEDROCK_MODEL_ID": "global.openai.gpt-6.2-sol", "AWS_REGION": "us-west-2"}

    assert bedrock_settings({**env, "UNDERWRITING_EFFORT": "high"}) == BedrockSettings(
        model_id="global.openai.gpt-6.2-sol", region="us-west-2", effort="high"
    )


def test_bedrock_settings_ignores_underwriting_model() -> None:
    # UNDERWRITING_MODEL is a bare id for the OpenAI API. Bedrock cannot invoke it.
    settings = bedrock_settings({"UNDERWRITING_MODEL": "gpt-6.2-sol"})

    assert settings.model_id == DEFAULT_BEDROCK_MODEL_ID


def test_bedrock_settings_with_effort_bedrock_does_not_accept_raises_value_error() -> None:
    with pytest.raises(ValueError, match="UNDERWRITING_EFFORT"):
        bedrock_settings({"UNDERWRITING_EFFORT": "minimal"})

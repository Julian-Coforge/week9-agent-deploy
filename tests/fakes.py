"""Deterministic fakes shared by unit and integration tests. No network, no clock."""

from collections.abc import Sequence
from datetime import UTC, datetime

from underwriting.domain.errors import ProviderUnavailableError
from underwriting.observability.trace_event import TraceEvent
from underwriting.ports import LLMRequest, LLMResponse

FAKE_MODEL = "claude-opus-5-5"


class UnexpectedCallError(BaseException):
    """Raised by exploding fakes. A ``BaseException``, not an ``Exception``, so the
    pipeline's escalate-anything safety net cannot swallow it: the test fails."""


class ScriptedLLM:
    """Returns scripted outputs in order and records every request it receives.

    A script entry is either the content string to return or an exception to raise,
    so one fake covers success, malformed output and failure paths.
    """

    def __init__(
        self,
        script: Sequence[str | Exception],
        input_tokens: int = 700,
        output_tokens: int = 200,
        model: str = FAKE_MODEL,
    ) -> None:
        self._script = list(script)
        self._model = model
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        step = self._script.pop(0)
        if isinstance(step, Exception):
            raise step
        return LLMResponse(
            content=step,
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
            model=self._model,
        )


class ExplodingLLM:
    """Fails the test if called. Proves a request was routed elsewhere."""

    def complete(self, request: LLMRequest) -> LLMResponse:
        raise UnexpectedCallError(f"this model must not be called ({request.prompt_version})")


class FakeClock:
    """A fixed wall time, and a monotonic clock that advances ``tick_ms`` per reading.

    The tracer reads the monotonic clock once at the start and once at the end of
    a span, so every span lasts exactly ``tick_ms``.
    """

    def __init__(
        self, wall: datetime = datetime(2026, 12, 1, 14, 0, tzinfo=UTC), tick_ms: float = 250.0
    ) -> None:
        self._wall = wall
        self._tick_ms = tick_ms
        self._readings = 0

    def now(self) -> datetime:
        return self._wall

    def monotonic_ms(self) -> float:
        reading = self._readings * self._tick_ms
        self._readings += 1
        return reading


class InMemoryTraceSink:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)


class RecordingSleeper:
    """Records requested waits instead of sleeping, so retry tests take no time."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)


class BrokenLLM:
    """Raises an exception the pipeline does not classify, like a bug would."""

    def complete(self, request: LLMRequest) -> LLMResponse:
        raise KeyError("unexpected_field")


class UnavailableLLM:
    """A provider that rejects every call, like one with a bad key or a spent budget."""

    def __init__(self, reason: str = "AuthenticationError: invalid x-api-key") -> None:
        self._reason = reason
        self.calls = 0

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        raise ProviderUnavailableError(self._reason)

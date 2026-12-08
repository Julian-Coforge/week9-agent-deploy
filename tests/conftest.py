"""Shared test setup: fast tests cannot reach the network or see real credentials.

Applied to every test automatically. Only tests marked `slow` or `eval` get through, and
those are excluded from the default run (see pyproject.toml).
"""

import os
import socket
from typing import NoReturn

import pytest

# Variables that carry real keys or endpoints: OpenAI API, AWS / Bedrock, Ollama host.
# ANTHROPIC_ stays blocked: the Week 8 key may still be exported in a developer's shell.
BLOCKED_ENV_PREFIXES = ("OPENAI_", "ANTHROPIC_", "AWS_", "OLLAMA_")


class NetworkBlockedError(RuntimeError):
    pass


def _blocked(*args: object, **kwargs: object) -> NoReturn:
    raise NetworkBlockedError("fast tests may not use the network; mark the test slow")


@pytest.fixture(autouse=True)
def fast_test_isolation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("slow") or request.node.get_closest_marker("eval"):
        return
    for name in list(os.environ):
        if name.startswith(BLOCKED_ENV_PREFIXES):
            monkeypatch.delenv(name)
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)

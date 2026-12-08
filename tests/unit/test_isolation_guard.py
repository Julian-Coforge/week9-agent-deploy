"""Proves the guard in tests/conftest.py works, so a refactor cannot switch it off unnoticed."""

import os
import socket
from collections.abc import Iterator

import pytest


@pytest.fixture(scope="module")
def exported_api_key() -> Iterator[None]:
    # Module scope runs before the function-scoped guard, like a key exported in the shell.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ANTHROPIC_API_KEY", "planted-not-a-real-key")
        yield


def test_fast_test_when_opening_a_connection_is_blocked() -> None:
    with (
        socket.socket() as sock,
        pytest.raises(RuntimeError, match="fast tests may not use the network"),
    ):
        sock.connect(("127.0.0.1", 9))


def test_fast_test_when_resolving_a_hostname_is_blocked() -> None:
    with pytest.raises(RuntimeError, match="fast tests may not use the network"):
        socket.getaddrinfo("localhost", 443)


def test_fast_test_when_shell_exports_api_key_cannot_see_it(exported_api_key: None) -> None:
    assert "ANTHROPIC_API_KEY" not in os.environ

"""The air-gap probe's verdicts with fake attempts: no network, no subprocess (WEE-11).

The probe runs inside the intake container on the internal `uw-airgap` network. A check
passes when the outcome matches the expectation: the internet and PyPI must be out of
reach, and Ollama must answer. The slow twins in tests/integration/test_airgap.py run the
real probe in Docker.
"""

import io
import urllib.error
from collections.abc import Callable, Sequence
from email.message import Message

import pytest

from underwriting.airgap_probe import (
    EXIT_PROBE_FAILED,
    PIP_PROBE_PACKAGE,
    AttemptFailedError,
    Check,
    CommandOutcome,
    default_checks,
    fetch,
    pip_install,
    reach,
    run_check,
    run_probe,
)
from underwriting.cli import EXIT_OK

OPENAI_URL = "https://api.openai.com"


def _succeeds() -> None:
    return None


def _refused() -> None:
    raise urllib.error.URLError("[Errno -3] Temporary failure in name resolution")


def _check(expect_reachable: bool, succeeds: bool) -> Check:
    return Check(
        name="example",
        target="https://example.test",
        expect_reachable=expect_reachable,
        attempt=_succeeds if succeeds else _refused,
    )


def _http_error(url: str, _timeout_seconds: float) -> bytes:
    # A real body stream: with fp=None, HTTPError opens a temp file that is never closed.
    body = io.BytesIO(b'{"error": "unauthorized"}')
    raise urllib.error.HTTPError(url, 401, "Unauthorized", Message(), body)


def _closed_http_error(url: str, _timeout_seconds: float) -> bytes:
    """An error status whose body is already closed, for code that lets the error escape."""
    body = io.BytesIO(b"unavailable")
    error = urllib.error.HTTPError(url, 503, "Service Unavailable", Message(), body)
    error.close()
    raise error


def _connection_refused(_url: str, _timeout_seconds: float) -> bytes:
    raise urllib.error.URLError("[Errno 111] Connection refused")


def _reached(attempt: Callable[[], None]) -> bool:
    """Whether ``run_check`` counts the attempt as having reached its target."""
    return run_check(Check("probe", "target", expect_reachable=True, attempt=attempt)).passed


PIP_OFFLINE_OUTPUT = (
    "WARNING: Retrying after connection broken\n"
    "ERROR: No matching distribution found for requests\n"
)


class RecordingRunner:
    """Stands in for ``subprocess.run``: records the command, returns a fixed outcome."""

    def __init__(self, returncode: int, output: str = "") -> None:
        self.outcome = CommandOutcome(returncode, output)
        self.commands: list[Sequence[str]] = []

    def __call__(self, command: Sequence[str], timeout_seconds: float, /) -> CommandOutcome:
        self.commands.append(command)
        return self.outcome


# ---------- run_check: a check passes when the outcome matches the expectation ----------
def test_run_check_blocked_target_that_is_refused_passes() -> None:
    assert run_check(_check(expect_reachable=False, succeeds=False)).passed


def test_run_check_blocked_target_that_answers_fails() -> None:
    assert not run_check(_check(expect_reachable=False, succeeds=True)).passed


def test_run_check_reachable_target_that_answers_passes() -> None:
    assert run_check(_check(expect_reachable=True, succeeds=True)).passed


def test_run_check_reachable_target_that_is_refused_fails() -> None:
    assert not run_check(_check(expect_reachable=True, succeeds=False)).passed


def test_run_check_refusal_detail_names_the_error() -> None:
    result = run_check(_check(expect_reachable=False, succeeds=False))

    assert result.detail.startswith("URLError: ")


def test_run_check_pip_failure_counts_as_refused() -> None:
    def pip_refused() -> None:
        raise AttemptFailedError("exit 1")

    check = Check("pip", "pip install x", expect_reachable=False, attempt=pip_refused)

    assert run_check(check).passed


# ---------- run_probe: every check must pass ----------
def test_run_probe_when_every_check_passes_returns_exit_ok() -> None:
    checks = [_check(False, False), _check(True, True)]

    assert run_probe(checks, io.StringIO()) == EXIT_OK


def test_run_probe_when_one_check_fails_returns_probe_failed() -> None:
    checks = [_check(False, True), _check(True, True)]

    assert run_probe(checks, io.StringIO()) == EXIT_PROBE_FAILED


def test_run_probe_prints_one_verdict_line_per_check() -> None:
    out = io.StringIO()

    run_probe([_check(False, False), _check(False, True)], out)

    lines = out.getvalue().splitlines()
    assert [line.split()[0] for line in lines[1:3]] == ["PASS", "FAIL"]


def test_run_probe_prints_a_summary_with_the_pass_count() -> None:
    out = io.StringIO()

    run_probe([_check(False, False), _check(False, True)], out)

    assert out.getvalue().splitlines()[-1] == "air-gap probe FAILED: 1 of 2 checks passed"


# ---------- reach: any HTTP answer means the network was crossed ----------
def test_reach_when_server_answers_with_error_status_counts_as_reached() -> None:
    assert _reached(lambda: reach(OPENAI_URL, 5.0, get=_http_error))


def test_reach_when_no_connection_is_made_raises_url_error() -> None:
    with pytest.raises(urllib.error.URLError):
        reach(OPENAI_URL, 5.0, get=_connection_refused)


# ---------- fetch: Ollama must answer with a success status ----------
def test_fetch_when_server_answers_with_error_status_raises_http_error() -> None:
    with pytest.raises(urllib.error.HTTPError):
        fetch("http://ollama:11434/api/tags", 5.0, get=_closed_http_error)


# ---------- pip_install: must reach the package index, never answer from local files ----------
def test_pip_install_when_pip_exits_non_zero_raises_attempt_failed() -> None:
    with pytest.raises(AttemptFailedError, match="exit 1"):
        pip_install(run=RecordingRunner(returncode=1))


def test_pip_install_refusal_shows_pips_last_output_line() -> None:
    with pytest.raises(AttemptFailedError, match=r"No matching distribution found for requests$"):
        pip_install(run=RecordingRunner(returncode=1, output=PIP_OFFLINE_OUTPUT))


def test_pip_install_when_pip_exits_zero_counts_as_reached() -> None:
    assert _reached(lambda: pip_install(run=RecordingRunner(returncode=0)))


@pytest.mark.parametrize(
    "flag",
    ["--dry-run", "--ignore-installed", "--no-cache-dir"],
    ids=["writes-nothing", "ignores-installed-copy", "ignores-cache"],
)
def test_pip_install_asks_the_index_for_the_package(flag: str) -> None:
    runner = RecordingRunner(returncode=0)

    pip_install(run=runner)

    assert flag in runner.commands[0]


def test_pip_install_names_the_probe_package_last() -> None:
    runner = RecordingRunner(returncode=0)

    pip_install(run=runner)

    assert runner.commands[0][-1] == PIP_PROBE_PACKAGE


# ---------- default_checks: what the container probes ----------
def test_default_checks_targets_internet_pypi_and_ollama() -> None:
    checks = default_checks({"OLLAMA_HOST": "http://ollama:11434"})

    assert [check.target for check in checks] == [
        OPENAI_URL,
        f"pip install {PIP_PROBE_PACKAGE}",
        "http://ollama:11434/api/tags",
    ]


def test_default_checks_expect_only_ollama_reachable() -> None:
    checks = default_checks({"OLLAMA_HOST": "http://ollama:11434"})

    assert [check.expect_reachable for check in checks] == [False, False, True]


def test_default_checks_without_ollama_host_uses_the_adapter_default() -> None:
    checks = default_checks({})

    assert checks[-1].target == "http://localhost:11434/api/tags"

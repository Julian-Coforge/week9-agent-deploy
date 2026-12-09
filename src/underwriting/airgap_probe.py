"""Air-gap probe: proves, from inside the intake container, what it can and cannot reach.

Run as ``uw probe-airgap`` in the container on the internal ``uw-airgap`` Docker network
(PLAN.md §2b, WEE-11). Three checks, each a verdict on one attempt:

- HTTPS to ``api.openai.com`` must fail: no route to the internet.
- ``pip install`` must fail: nothing can be installed after the image was loaded.
- Ollama's ``/api/tags`` must answer: the one service the agent needs is on the network.

A check passes when the outcome matches the expectation, so a container that can reach
the internet fails the probe. Exit code 0 only when every check passes.
"""

import os
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, TextIO

from underwriting.adapters.ollama_llm import DEFAULT_OLLAMA_HOST

EXTERNAL_URL = "https://api.openai.com"
TAGS_PATH = "/api/tags"
# Not installed in the image, and --ignore-installed makes pip ask the index anyway.
PIP_PROBE_PACKAGE = "requests"
ATTEMPT_TIMEOUT_SECONDS = 5.0
# pip's own retries and timeout are short, so a blocked index fails in seconds.
PIP_TIMEOUT_SECONDS = 60.0

EXIT_PROBE_OK = 0
EXIT_PROBE_FAILED = 1


class AttemptFailedError(Exception):
    """An attempt that did not reach its target, reported by something other than ``OSError``."""


class HttpGet(Protocol):
    """Fetches ``url`` and returns the body. Raises the standard library's own errors."""

    def __call__(self, url: str, timeout_seconds: float, /) -> bytes: ...


@dataclass(frozen=True)
class CommandOutcome:
    returncode: int
    output: str
    """stdout and stderr together."""


class CommandRunner(Protocol):
    """Runs ``command`` and returns its exit code and output."""

    def __call__(self, command: Sequence[str], timeout_seconds: float, /) -> CommandOutcome: ...


def urllib_get(
    url: str, timeout_seconds: float
) -> bytes:  # pragma: no cover - real network, exercised by the slow air-gap test
    with urllib.request.urlopen(url, timeout=timeout_seconds) as response:
        body: bytes = response.read()
        return body


def subprocess_run(
    command: Sequence[str], timeout_seconds: float
) -> CommandOutcome:  # pragma: no cover - real subprocess, exercised by the slow air-gap test
    completed = subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_seconds,
    )
    return CommandOutcome(completed.returncode, completed.stdout + completed.stderr)


@dataclass(frozen=True)
class Check:
    """One attempt and what it should do: reach its target, or be refused."""

    name: str
    target: str
    expect_reachable: bool
    attempt: Callable[[], None]


@dataclass(frozen=True)
class CheckResult:
    name: str
    target: str
    passed: bool
    detail: str


def run_check(check: Check) -> CheckResult:
    """Make the attempt once. Refused means it raised ``OSError`` or ``AttemptFailedError``."""
    try:
        check.attempt()
    except (OSError, AttemptFailedError) as error:
        reached, detail = False, f"{type(error).__name__}: {error}"
    else:
        reached, detail = True, "reached"
    return CheckResult(check.name, check.target, reached == check.expect_reachable, detail)


def reach(url: str, timeout_seconds: float, get: HttpGet = urllib_get) -> None:
    """Return when the server answered at all.

    An HTTP error status, such as a 401 from OpenAI without a key, still crossed the
    network, so it counts as reached. Only a failure to connect raises.
    """
    try:
        get(url, timeout_seconds)
    except urllib.error.HTTPError as error:
        # The error holds the response body; close it (Python 3.14 warns when it is left open).
        error.close()
        return


def fetch(url: str, timeout_seconds: float, get: HttpGet = urllib_get) -> None:
    """Return only when the server answered with a success status.

    Strict, unlike ``reach``: an error status from Ollama (``HTTPError``, an ``OSError``)
    means it is not serving, so the check fails.
    """
    get(url, timeout_seconds)


def pip_install(run: CommandRunner = subprocess_run) -> None:
    """Ask pip to resolve a package from the index, without installing or caching it.

    A refusal carries pip's last output line, so the probe shows why pip failed (for
    example ``No matching distribution found``), not only that it did.
    """
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--dry-run",
        "--ignore-installed",
        "--no-deps",
        "--no-cache-dir",
        "--disable-pip-version-check",
        "--retries",
        "0",
        "--timeout",
        "5",
        PIP_PROBE_PACKAGE,
    ]
    outcome = run(command, PIP_TIMEOUT_SECONDS)
    if outcome.returncode != 0:
        lines = outcome.output.strip().splitlines() or [""]
        raise AttemptFailedError(f"exit {outcome.returncode}: {lines[-1]}")


def default_checks(env: Mapping[str, str]) -> list[Check]:
    """The three checks, with Ollama at the same ``OLLAMA_HOST`` the agent uses."""
    tags_url = env.get("OLLAMA_HOST", DEFAULT_OLLAMA_HOST).rstrip("/") + TAGS_PATH
    return [
        Check(
            "external HTTPS is blocked",
            EXTERNAL_URL,
            expect_reachable=False,
            attempt=lambda: reach(EXTERNAL_URL, ATTEMPT_TIMEOUT_SECONDS),
        ),
        Check(
            "pip install is blocked",
            f"pip install {PIP_PROBE_PACKAGE}",
            expect_reachable=False,
            attempt=pip_install,
        ),
        Check(
            "Ollama answers",
            tags_url,
            expect_reachable=True,
            attempt=lambda: fetch(tags_url, ATTEMPT_TIMEOUT_SECONDS),
        ),
    ]


def run_probe(checks: Sequence[Check], out: TextIO) -> int:
    """Run every check, print one verdict line each and a summary. 0 only if all pass."""
    print("air-gap probe", file=out)
    results = [run_check(check) for check in checks]
    for result in results:
        verdict = "PASS" if result.passed else "FAIL"
        print(f"{verdict}  {result.name:<26} {result.target}  ({result.detail})", file=out)
    passed = sum(result.passed for result in results)
    outcome = "passed" if passed == len(results) else "FAILED"
    print(f"air-gap probe {outcome}: {passed} of {len(results)} checks passed", file=out)
    return EXIT_PROBE_OK if passed == len(results) else EXIT_PROBE_FAILED


def run_airgap_probe_from_environment(
    out: TextIO,
) -> int:  # pragma: no cover - real network and pip, exercised by the slow air-gap test
    return run_probe(default_checks(os.environ), out)

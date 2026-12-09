"""The air-gap proof on real Docker (WEE-11): slow twins of tests/unit/test_airgap_probe.py.

Needs Docker, the `uw-airgap` network with Ollama on it (`make airgap-up`), and the intake
image name in UW_AIRGAP_IMAGE. Run with `make airgap-check`. Local only: CI has no model.
"""

import functools
import os
import subprocess

import pytest

from tests.unit.data.test_frozen_inputs import TEST_INPUT_SHA256

IMAGE = os.environ.get("UW_AIRGAP_IMAGE", "")
NETWORK = "uw-airgap"
OLLAMA_HOST = "http://ollama:11434"
PROBE_TIMEOUT_SECONDS = 180
# llama3.2:3b on a Mac's CPU inside Docker (no GPU): allow several minutes for one run.
RUN_TIMEOUT_SECONDS = 600

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not IMAGE, reason="UW_AIRGAP_IMAGE not set"),
]


def _docker(*arguments: str, timeout_seconds: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_seconds,
    )


def _run_in_airgap(*arguments: str, timeout_seconds: float) -> subprocess.CompletedProcess[str]:
    """Run the intake image on the internal network only, as `make airgap-run` does."""
    return _docker(
        "run",
        "--rm",
        "--read-only",
        "--tmpfs",
        "/tmp",
        "--network",
        NETWORK,
        "--env",
        f"OLLAMA_HOST={OLLAMA_HOST}",
        "--env",
        "UW_LLM_BACKEND=ollama",
        IMAGE,
        *arguments,
        timeout_seconds=timeout_seconds,
    )


@functools.cache
def _probe_lines() -> tuple[str, ...]:
    """The probe's output, run once for all the probe tests."""
    result = _run_in_airgap("probe-airgap", timeout_seconds=PROBE_TIMEOUT_SECONDS)
    return tuple(result.stdout.splitlines())


def _verdict(check_name: str) -> str:
    """PASS or FAIL for one check, or MISSING if the probe did not report it."""
    lines = [line for line in _probe_lines() if f"  {check_name} " in line]
    return lines[0].split()[0] if lines else "MISSING"


# ---------- the network itself ----------
def test_airgap_network_is_internal() -> None:
    inspected = _docker(
        "network", "inspect", "--format", "{{.Internal}}", NETWORK, timeout_seconds=30
    )

    assert inspected.stdout.strip() == "true"


# ---------- the probe, from inside the intake container ----------
def test_airgap_probe_external_https_fails() -> None:
    assert _verdict("external HTTPS is blocked") == "PASS"


def test_airgap_probe_pip_install_fails() -> None:
    assert _verdict("pip install is blocked") == "PASS"


def test_airgap_probe_ollama_tags_succeeds() -> None:
    assert _verdict("Ollama answers") == "PASS"


# ---------- the frozen test input, end to end ----------
def test_airgap_intake_run_shows_the_frozen_input_sha256() -> None:
    result = _run_in_airgap(
        "run",
        "docs/test_input.json",
        "--step",
        "intake",
        "--request-timeout",
        "300",
        timeout_seconds=RUN_TIMEOUT_SECONDS,
    )

    assert result.returncode == 0
    assert result.stdout.splitlines()[0] == f"input_sha256 {TEST_INPUT_SHA256}"

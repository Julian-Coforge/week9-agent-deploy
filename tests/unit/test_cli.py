"""CLI wiring with a scripted model: no network, no key."""

import hashlib
import io
import json
import logging
from collections.abc import Mapping
from pathlib import Path

import pytest

from tests.fakes import FAKE_MODEL, ScriptedLLM
from tests.unit.data.test_frozen_inputs import REPO_ROOT, TEST_INPUT_SHA256
from underwriting.adapters.ollama_llm import OllamaLLM
from underwriting.cli import (
    EXIT_OK,
    EXIT_PERMANENT_FAILURE,
    EXIT_TRANSIENT_FAILURE,
    LLMBuilder,
    build_llm,
    configure_logging,
    input_sha256,
    load_application,
    main,
    run_intake,
)
from underwriting.domain.errors import TransientError
from underwriting.domain.models import RawApplication
from underwriting.observability.redaction import REDACTED, PiiRedactionFilter
from underwriting.ports import LLMClient

APPLICATION = RawApplication(
    application_id="APP-001", submitted_text="text", form_fields={"national_id": "123-45-6789"}
)

EXTRACTION = json.dumps(
    {
        "full_name": "Priya Raman",
        "date_of_birth": "1986-04-12",
        "national_id": "123-45-6789",
        "coverage_type": "home",
        "sum_insured_usd": 420000,
        "property_postcode": "02139",
        "declared_prior_claims": [],
        "missing_fields": [],
    }
)

MISSING = json.dumps({**json.loads(EXTRACTION), "missing_fields": ["date_of_birth"]})


def _write_application(tmp_path: Path) -> Path:
    path = tmp_path / "app.json"
    path.write_text(APPLICATION.model_dump_json())
    return path


# ---------- load_application ----------
def test_load_application_reads_json_file(tmp_path: Path) -> None:
    assert load_application(_write_application(tmp_path)) == APPLICATION


# ---------- input_sha256: same input, same fingerprint on every deployment (WEE-11) ----------
def test_input_sha256_of_frozen_test_input_matches_recorded_value() -> None:
    assert input_sha256(REPO_ROOT / "docs" / "test_input.json") == TEST_INPUT_SHA256


def test_main_prints_input_sha256_of_the_input_file(tmp_path: Path) -> None:
    path, out = _write_application(tmp_path), io.StringIO()

    main(["run", str(path)], llm_factory=lambda _timeout: ScriptedLLM([EXTRACTION]), out=out)

    assert f"input_sha256 {hashlib.sha256(path.read_bytes()).hexdigest()}\n" in out.getvalue()


def test_main_prints_input_sha256_first_even_when_intake_fails(tmp_path: Path) -> None:
    out = io.StringIO()

    main(
        ["run", str(_write_application(tmp_path))],
        llm_factory=lambda _timeout: ScriptedLLM([MISSING]),
        out=out,
    )

    assert out.getvalue().startswith("input_sha256 ")


# ---------- run_intake ----------
def test_run_intake_success_returns_exit_ok() -> None:
    assert run_intake(APPLICATION, ScriptedLLM([EXTRACTION]), io.StringIO()) == EXIT_OK


def test_run_intake_masks_national_id_in_output() -> None:
    out = io.StringIO()

    run_intake(APPLICATION, ScriptedLLM([EXTRACTION]), out)

    assert "123-45-6789" not in out.getvalue()


@pytest.mark.parametrize(
    "value",
    ["Priya Raman", "1986-04-12", "02139", "123-45-6789"],
    ids=["full_name", "date_of_birth", "property_postcode", "national_id"],
)
def test_run_intake_redacts_listed_pii_in_printed_profile(value: str) -> None:
    out = io.StringIO()

    run_intake(APPLICATION, ScriptedLLM([EXTRACTION]), out)

    assert value not in out.getvalue()


def test_run_intake_prints_redaction_marker_for_name() -> None:
    out = io.StringIO()

    run_intake(APPLICATION, ScriptedLLM([EXTRACTION]), out)

    assert f'"full_name": "{REDACTED}"' in out.getvalue()


def test_run_intake_failure_masks_pii_in_error_line() -> None:
    out = io.StringIO()

    run_intake(APPLICATION, ScriptedLLM([TransientError("echoed 123-45-6789")]), out)

    assert out.getvalue() == f"intake failed (transient): echoed {REDACTED}\n"


def test_run_intake_prints_token_counts() -> None:
    out = io.StringIO()

    run_intake(APPLICATION, ScriptedLLM([EXTRACTION], input_tokens=712, output_tokens=214), out)

    assert "tokens in 712 out 214 total 926" in out.getvalue()


def test_run_intake_prints_cost() -> None:
    out = io.StringIO()

    run_intake(APPLICATION, ScriptedLLM([EXTRACTION], input_tokens=712, output_tokens=214), out)

    assert "cost $0.007128" in out.getvalue()


def test_run_intake_missing_field_returns_permanent_exit_code() -> None:
    assert run_intake(APPLICATION, ScriptedLLM([MISSING]), io.StringIO()) == EXIT_PERMANENT_FAILURE


def test_run_intake_timeout_returns_transient_exit_code() -> None:
    llm = ScriptedLLM([TransientError("APITimeoutError")])

    assert run_intake(APPLICATION, llm, io.StringIO()) == EXIT_TRANSIENT_FAILURE


# ---------- build_llm: backend and model come from config ----------
class RecordingBuilder:
    """A backend builder that records what it was asked to build and returns a fake."""

    def __init__(self) -> None:
        self.llm = ScriptedLLM([])
        self.calls: list[tuple[str, float]] = []

    def __call__(self, model: str, timeout_seconds: float, env: Mapping[str, str]) -> LLMClient:
        self.calls.append((model, timeout_seconds))
        return self.llm


def _backends(**builders: RecordingBuilder) -> dict[str, LLMBuilder]:
    return dict(builders)


def test_build_llm_with_unknown_backend_raises_value_error() -> None:
    with pytest.raises(ValueError, match="UW_LLM_BACKEND"):
        build_llm({"UW_LLM_BACKEND": "gemini"}, backends=_backends(openai=RecordingBuilder()))


def test_build_llm_with_backend_env_unset_defaults_to_openai() -> None:
    openai = RecordingBuilder()

    llm = build_llm({}, backends=_backends(openai=openai, ollama=RecordingBuilder()))

    assert llm is openai.llm


def test_build_llm_with_backend_env_set_uses_that_backend() -> None:
    ollama = RecordingBuilder()

    llm = build_llm(
        {"UW_LLM_BACKEND": "ollama"},
        backends=_backends(openai=RecordingBuilder(), ollama=ollama),
    )

    assert llm is ollama.llm


def test_build_llm_with_model_env_unset_uses_gpt_6_2_sol() -> None:
    openai = RecordingBuilder()

    build_llm({}, backends=_backends(openai=openai))

    assert openai.calls == [("gpt-6.2-sol", 60.0)]


def test_build_llm_with_model_env_set_passes_that_model() -> None:
    openai = RecordingBuilder()

    build_llm({"UNDERWRITING_MODEL": "gpt-6.1-sol"}, backends=_backends(openai=openai))

    assert openai.calls == [("gpt-6.1-sol", 60.0)]


def test_build_llm_passes_request_timeout_to_backend() -> None:
    openai = RecordingBuilder()

    build_llm({}, timeout_seconds=0.001, backends=_backends(openai=openai))

    assert openai.calls == [("gpt-6.2-sol", 0.001)]


def test_build_llm_default_backends_offer_ollama_and_openai_until_bedrock_lands() -> None:
    with pytest.raises(ValueError, match=r"available: ollama, openai$"):
        build_llm({"UW_LLM_BACKEND": "gemini"})


def test_build_llm_with_backend_ollama_returns_ollama_llm() -> None:
    llm = build_llm({"UW_LLM_BACKEND": "ollama"})

    assert isinstance(llm, OllamaLLM)


# ---------- configure_logging: every line on stdout is redacted (WEE-7) ----------
def _private_root(name: str) -> logging.Logger:
    """A stand-in for the root logger, so tests never touch the real one."""
    logger = logging.getLogger(f"uw_cli_test.{name}")
    logger.propagate = False
    logger.handlers.clear()
    return logger


def test_configure_logging_redacts_records_from_child_loggers() -> None:
    root, stream = _private_root("child"), io.StringIO()
    configure_logging(stream, root)

    logging.getLogger(f"{root.name}.anthropic").warning("retrying 123-45-6789")

    assert stream.getvalue() == f"retrying {REDACTED}\n"


def test_configure_logging_twice_keeps_one_handler() -> None:
    root = _private_root("twice")

    configure_logging(io.StringIO(), root)
    configure_logging(io.StringIO(), root)

    assert len(root.handlers) == 1


def test_main_installs_redaction_on_the_root_logger(tmp_path: Path) -> None:
    root = _private_root("main")

    main(
        ["run", str(_write_application(tmp_path))],
        llm_factory=lambda _timeout: ScriptedLLM([EXTRACTION]),
        out=io.StringIO(),
        root_logger=root,
    )

    assert isinstance(root.handlers[0].filters[0], PiiRedactionFilter)


# ---------- main ----------
def test_main_run_intake_step_uses_injected_llm(tmp_path: Path) -> None:
    argv = ["run", "--step", "intake", str(_write_application(tmp_path))]

    assert (
        main(
            argv,
            llm_factory=lambda _timeout: ScriptedLLM([EXTRACTION]),
            out=io.StringIO(),
        )
        == EXIT_OK
    )


def test_main_without_command_exits_with_usage_error() -> None:
    with pytest.raises(SystemExit):
        main([], llm_factory=lambda _timeout: ScriptedLLM([]), out=io.StringIO())


# ---------- request timeout: a hung call must not block the case ----------
def _timeouts_passed(tmp_path: Path, *flags: str) -> list[float]:
    seen: list[float] = []

    def factory(timeout: float) -> LLMClient:
        seen.append(timeout)
        return ScriptedLLM([EXTRACTION], model=FAKE_MODEL)

    main(
        ["run", *flags, str(_write_application(tmp_path))],
        llm_factory=factory,
        out=io.StringIO(),
    )
    return seen


def test_main_default_request_timeout_is_sixty_seconds(tmp_path: Path) -> None:
    assert _timeouts_passed(tmp_path) == [60.0]


def test_main_request_timeout_flag_reaches_the_client(tmp_path: Path) -> None:
    assert _timeouts_passed(tmp_path, "--request-timeout", "0.001") == [0.001]


@pytest.mark.parametrize("value", ["0", "-1", "soon"], ids=["zero", "negative", "not-a-number"])
def test_main_invalid_request_timeout_is_usage_error(tmp_path: Path, value: str) -> None:
    with pytest.raises(SystemExit):
        _timeouts_passed(tmp_path, "--request-timeout", value)


# ---------- probe-airgap: the air-gap probe needs no input file and no model (WEE-11) ----------
def test_main_probe_airgap_returns_the_probe_exit_code() -> None:
    code = main(
        ["probe-airgap"],
        llm_factory=lambda _timeout: ScriptedLLM([]),
        out=io.StringIO(),
        airgap_probe=lambda _out: 1,
    )

    assert code == 1


def test_main_probe_airgap_prints_no_input_sha256() -> None:
    out = io.StringIO()

    main(
        ["probe-airgap"],
        llm_factory=lambda _timeout: ScriptedLLM([]),
        out=out,
        airgap_probe=lambda _out: EXIT_OK,
    )

    assert "input_sha256" not in out.getvalue()

"""Command-line entry point: the only place real dependencies are wired.

Usage:
    uw run --step intake docs/test_input.json
    uw run --step intake --request-timeout 0.001 <file>   (a real SDK timeout, transient exit)

Week 9 deploys the intake agent only, so this is the Week 8 CLI cut down to its intake
path (WEE-5). ``build_llm`` picks the model client; M1 (WEE-6) adds backend selection.
"""

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TextIO, cast

from underwriting.agents.intake import intake_agent
from underwriting.domain.errors import PermanentError, TransientError
from underwriting.domain.models import RawApplication
from underwriting.observability.masking import mask_identifier
from underwriting.observability.pricing import call_cost_usd
from underwriting.observability.usage import UsageRecorder
from underwriting.ports import LLMClient

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "low"
REQUEST_TIMEOUT_SECONDS = 60.0

EXIT_OK = 0
EXIT_PERMANENT_FAILURE = 2
EXIT_TRANSIENT_FAILURE = 3


def load_application(path: Path) -> RawApplication:
    return RawApplication.model_validate_json(path.read_text())


def run_intake(application: RawApplication, llm: LLMClient, out: TextIO) -> int:
    """Run the intake agent once and print the masked profile, tokens and cost."""
    recorder = UsageRecorder(llm)
    try:
        profile = intake_agent(application, recorder)
    except PermanentError as error:
        print(f"intake failed permanently: {error}", file=out)
        return EXIT_PERMANENT_FAILURE
    except TransientError as error:
        print(f"intake failed (transient): {error}", file=out)
        return EXIT_TRANSIENT_FAILURE

    shown = profile.model_copy(update={"national_id": mask_identifier(profile.national_id)})
    print(f"intake_agent  {application.application_id}", file=out)
    print(json.dumps(shown.model_dump(mode="json"), indent=2, ensure_ascii=False), file=out)
    for response in recorder.responses:
        cost = call_cost_usd(response.model, response.input_tokens, response.output_tokens)
        total = response.input_tokens + response.output_tokens
        print(
            f"model {response.model}  tokens in {response.input_tokens} "
            f"out {response.output_tokens} total {total}  cost ${cost:.6f}",
            file=out,
        )
    return EXIT_OK


def configured_default_model() -> str:  # pragma: no cover - reads the real .env
    """The model intake uses (``UNDERWRITING_MODEL``)."""
    from dotenv import load_dotenv

    load_dotenv()
    return os.environ.get("UNDERWRITING_MODEL", DEFAULT_MODEL)


def build_llm(
    model: str, timeout_seconds: float = REQUEST_TIMEOUT_SECONDS
) -> LLMClient:  # pragma: no cover - real network wiring, exercised by eval tests
    """One Claude client for one model.

    ``timeout_seconds`` bounds each request; the SDK's own default is far longer.
    """
    import anthropic
    from dotenv import load_dotenv

    from underwriting.adapters.anthropic_llm import AnthropicLLM, Effort

    load_dotenv()
    client = anthropic.Anthropic(max_retries=0, timeout=timeout_seconds)
    effort = cast(Effort, os.environ.get("UNDERWRITING_EFFORT", DEFAULT_EFFORT))
    return AnthropicLLM(client, model=model, effort=effort)


def _positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected seconds, got {value!r}") from None
    if seconds <= 0:
        raise argparse.ArgumentTypeError(f"timeout must be positive, got {value!r}")
    return seconds


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="uw", description="Underwriting intake agent")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the intake agent on one application file")
    run.add_argument("application", type=Path, help="path to an application JSON file")
    run.add_argument(
        "--step",
        choices=["intake"],
        default="intake",
        help="intake (default and only step): the intake agent alone",
    )
    run.add_argument(
        "--request-timeout",
        type=_positive_seconds,
        default=REQUEST_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help=f"client timeout per model request (default {REQUEST_TIMEOUT_SECONDS:.0f})",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    llm_factory: Callable[[str, float], LLMClient] = build_llm,
    out: TextIO = sys.stdout,
    default_model: Callable[[], str] = configured_default_model,
) -> int:
    """Entry point. ``llm_factory(model, timeout)`` builds the model client; tests pass fakes."""
    args = _parser().parse_args(argv)
    application = load_application(args.application)
    llm = llm_factory(default_model(), args.request_timeout)
    return run_intake(application, llm, out)

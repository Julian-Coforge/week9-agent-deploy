"""Command-line entry point: the only place real dependencies are wired.

Usage:
    uw run --step intake docs/test_input.json
    uw run --step intake --request-timeout 0.001 <file>   (a real SDK timeout, transient exit)
    uw probe-airgap                                        (inside the air-gapped container)
    uw eval --backend openai --backend ollama --repeats 3  (scores every app, WEE-14)
    uw eval-merge eval/results.csv eval/results_bedrock.csv (one table from every leg)

Week 9 deploys the intake agent only, so this is the Week 8 CLI cut down to its intake
path (WEE-5). ``build_llm`` picks the backend from ``UW_LLM_BACKEND`` and the model from
``UNDERWRITING_MODEL`` (WEE-6). Vendor SDKs are imported only by their adapter.
"""

import argparse
import hashlib
import json
import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TextIO, cast

from underwriting.agents.intake import intake_agent
from underwriting.airgap_probe import run_airgap_probe_from_environment
from underwriting.domain.errors import PermanentError, TransientError
from underwriting.domain.models import RawApplication
from underwriting.evaluation.harness import (
    DEFAULT_MAX_COST_USD,
    BackendPlan,
    CostLimitError,
    EvalCase,
    EvalSettings,
    run_eval,
)
from underwriting.evaluation.report import (
    merge_results,
    read_results_csv,
    results_csv,
    results_markdown,
    summarise,
)
from underwriting.observability.pricing import call_cost_usd
from underwriting.observability.redaction import (
    PiiRedactionFilter,
    install_redaction,
    redact,
    redact_text,
)
from underwriting.observability.usage import UsageRecorder
from underwriting.ports import Clock, LLMClient, Sleeper

DEFAULT_BACKEND = "openai"
# Week 9 default for the OpenAI API backend (PLAN.md D15).
DEFAULT_MODEL = "gpt-6.2-sol"
DEFAULT_EFFORT = "low"
REQUEST_TIMEOUT_SECONDS = 60.0

LOG_HANDLER_NAME = "uw-stdout"
PROBE_COMMAND = "probe-airgap"
EVAL_COMMAND = "eval"
MERGE_COMMAND = "eval-merge"

# Backends ``uw eval`` runs. Bedrock joins once Niraj's Bedrock results file lands (WEE-13).
EVAL_BACKENDS = ("ollama", "openai")
DEFAULT_EVAL_REPEATS = 3
APPLICATIONS_DIR = Path("data") / "applications"
EXPECTED_DIR = Path("eval") / "expected"
BASELINE_DIR = Path("eval") / "baseline"
RESULTS_CSV = Path("eval") / "results.csv"
RESULTS_MARKDOWN = Path("eval") / "results.md"
# Each backend's cost is projected from its recorded run on the frozen test input.
BASELINE_FILE = "app_003_{backend}.json"

EXIT_OK = 0
EXIT_PERMANENT_FAILURE = 2
EXIT_TRANSIENT_FAILURE = 3


def input_sha256(path: Path) -> str:
    """The SHA-256 of the input file's bytes: the same file gives the same value on every
    deployment, so the on-prem and AWS runs can be shown to share one input (WEE-11)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_application(path: Path) -> RawApplication:
    return RawApplication.model_validate_json(path.read_text())


def run_intake(application: RawApplication, llm: LLMClient, out: TextIO) -> int:
    """Run the intake agent once and print the redacted profile, tokens and cost.

    On Fargate everything on stdout goes to CloudWatch, so printed lines get the
    same redaction as log lines (WEE-7): listed fields show ``[REDACTED]``.
    """
    recorder = UsageRecorder(llm)
    try:
        profile = intake_agent(application, recorder)
    except PermanentError as error:
        print(f"intake failed permanently: {redact_text(str(error))}", file=out)
        return EXIT_PERMANENT_FAILURE
    except TransientError as error:
        print(f"intake failed (transient): {redact_text(str(error))}", file=out)
        return EXIT_TRANSIENT_FAILURE

    shown = redact(profile)
    print(f"intake_agent  {application.application_id}", file=out)
    print(json.dumps(shown, indent=2, ensure_ascii=False), file=out)
    for response in recorder.responses:
        cost = call_cost_usd(response.model, response.input_tokens, response.output_tokens)
        total = response.input_tokens + response.output_tokens
        print(
            f"model {response.model}  tokens in {response.input_tokens} "
            f"out {response.output_tokens} total {total}  cost ${cost:.6f}",
            file=out,
        )
    return EXIT_OK


def configure_logging(stream: TextIO, root_logger: logging.Logger) -> PiiRedactionFilter:
    """Send log lines to ``stream`` (stdout: CloudWatch on Fargate), redacted (WEE-7).

    Replaces a handler this function installed before, so calling it twice cannot
    write each line twice. Redaction is attached to every handler on the root logger,
    because records from SDK loggers propagate to root's handlers, not its filters.
    """
    for handler in [h for h in root_logger.handlers if h.get_name() == LOG_HANDLER_NAME]:
        root_logger.removeHandler(handler)
    handler = logging.StreamHandler(stream)
    handler.set_name(LOG_HANDLER_NAME)
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.INFO)
    return install_redaction(root_logger)


LLMBuilder = Callable[[str, float, Mapping[str, str]], LLMClient]
"""Builds one backend's client from ``(model, timeout_seconds, env)``."""


def _openai_backend(
    model: str, timeout_seconds: float, env: Mapping[str, str]
) -> LLMClient:  # pragma: no cover - real network wiring, exercised by eval tests
    # Imported here so a backend's SDK is loaded only when that backend is chosen.
    from underwriting.adapters.openai_llm import Effort, build_openai_llm

    effort = cast(Effort, env.get("UNDERWRITING_EFFORT", DEFAULT_EFFORT))
    return build_openai_llm(model, timeout_seconds, effort)


def _ollama_backend(model: str, timeout_seconds: float, env: Mapping[str, str]) -> LLMClient:
    """Ollama reads its own model from ``UW_OLLAMA_MODEL`` (WEE-8), not ``UNDERWRITING_MODEL``.

    ``UNDERWRITING_MODEL`` names a cloud model, so ``model`` is not used here.
    Building makes no connection, so this runs in the fast tests.
    """
    from underwriting.adapters.ollama_llm import build_ollama_llm

    return build_ollama_llm(env, timeout_seconds)


def _bedrock_backend(
    model: str, timeout_seconds: float, env: Mapping[str, str]
) -> LLMClient:  # pragma: no cover - builds a real boto3 client, which resolves AWS credentials
    """Bedrock reads its own model from ``UW_BEDROCK_MODEL_ID`` (M6), not ``UNDERWRITING_MODEL``.

    ``UNDERWRITING_MODEL`` is a bare id such as ``gpt-6.2-sol``, which Bedrock cannot invoke:
    it serves GPT-6.2 Sol only through an inference profile (PLAN.md D12). So ``model`` is
    not used here, as in ``_ollama_backend``. ``bedrock_settings`` is tested on its own.
    """
    from underwriting.adapters.bedrock import bedrock_settings, build_bedrock_llm

    return build_bedrock_llm(bedrock_settings(env), timeout_seconds)


BACKENDS: Mapping[str, LLMBuilder] = {
    "bedrock": _bedrock_backend,
    "ollama": _ollama_backend,
    "openai": _openai_backend,
}


def build_llm(
    env: Mapping[str, str],
    timeout_seconds: float = REQUEST_TIMEOUT_SECONDS,
    backends: Mapping[str, LLMBuilder] = BACKENDS,
) -> LLMClient:
    """The one place the backend is chosen: ``UW_LLM_BACKEND``, default ``openai``.

    ``timeout_seconds`` bounds each request; the SDK's own default is far longer.
    An unknown backend fails loudly rather than falling back to a paid one.
    """
    backend = env.get("UW_LLM_BACKEND", DEFAULT_BACKEND)
    if backend not in backends:
        available = ", ".join(sorted(backends))
        raise ValueError(f"unknown UW_LLM_BACKEND {backend!r}; available: {available}")
    model = env.get("UNDERWRITING_MODEL", DEFAULT_MODEL)
    return backends[backend](model, timeout_seconds, env)


def build_llm_from_environment(
    timeout_seconds: float = REQUEST_TIMEOUT_SECONDS,
) -> LLMClient:  # pragma: no cover - reads the real .env
    """``build_llm`` over the process environment, after loading ``.env``."""
    from dotenv import load_dotenv

    load_dotenv()
    return build_llm(os.environ, timeout_seconds)


# ---------- uw eval (WEE-14) ----------
def load_eval_cases(applications_dir: Path, expected_dir: Path) -> list[EvalCase]:
    """Each application file, paired with the expected profile of the same file name."""
    return [
        EvalCase(
            application=load_application(path),
            expected=json.loads((expected_dir / path.name).read_text()),
            input_sha256=input_sha256(path),
        )
        for path in sorted(applications_dir.glob("*.json"))
    ]


def load_backend_plan(backend: str, baseline_dir: Path) -> BackendPlan:
    """The backend's model and token counts, read from its recorded baseline run."""
    baseline = json.loads((baseline_dir / BASELINE_FILE.format(backend=backend)).read_text())
    return BackendPlan(
        backend=backend,
        model=baseline["model"],
        estimated_input_tokens=baseline["input_tokens"],
        estimated_output_tokens=baseline["output_tokens"],
    )


def run_eval_command(
    backends: Sequence[str],
    settings: EvalSettings,
    llm_for_backend: Callable[[str], LLMClient],
    root: Path,
    out: TextIO,
    clock: Clock,
    sleeper: Sleeper,
) -> int:
    """Run the eval, write ``eval/results.csv`` and ``eval/results.md``, print the table.

    Over the cost limit, it prints why and writes nothing. Nothing printed or written holds
    a profile value: rows carry field names and numbers only.
    """
    cases = load_eval_cases(root / APPLICATIONS_DIR, root / EXPECTED_DIR)
    plans = [load_backend_plan(backend, root / BASELINE_DIR) for backend in backends]
    try:
        rows = run_eval(
            plans, cases, settings, lambda plan: llm_for_backend(plan.backend), clock, sleeper
        )
    except CostLimitError as error:
        print(f"eval refused: {error}", file=out)
        return EXIT_PERMANENT_FAILURE
    table = results_markdown(summarise(rows))
    (root / RESULTS_CSV).write_text(results_csv(rows))
    (root / RESULTS_MARKDOWN).write_text(table)
    print(table, file=out)
    print(f"wrote {RESULTS_CSV} and {RESULTS_MARKDOWN}", file=out)
    return EXIT_OK


def run_merge_command(legs: Sequence[Path], table_path: Path, out: TextIO) -> int:
    """Write one Markdown table from results files run on different machines (WEE-14).

    ``uw eval`` writes this machine's legs; the Bedrock leg arrives as Niraj's own file. Legs
    with different inputs for the same application, or the same backend twice, are refused.
    """
    try:
        rows = merge_results([read_results_csv(path.read_text()) for path in legs])
    except ValueError as error:
        print(f"merge refused: {error}", file=out)
        return EXIT_PERMANENT_FAILURE
    table = results_markdown(summarise(rows))
    table_path.write_text(table)
    print(table, file=out)
    print(f"wrote {table_path}", file=out)
    return EXIT_OK


EvalCommand = Callable[[Sequence[str], EvalSettings, TextIO], int]
"""Runs ``uw eval`` for ``(backends, settings, out)``; tests pass a recording fake."""


def run_eval_from_environment(
    backends: Sequence[str], settings: EvalSettings, out: TextIO
) -> int:  # pragma: no cover - real models, real clock: exercised by running `uw eval`
    from dotenv import load_dotenv

    from underwriting.adapters.system_clock import SystemClock
    from underwriting.adapters.system_sleeper import SystemSleeper

    load_dotenv()

    def llm_for_backend(backend: str) -> LLMClient:
        return build_llm({**os.environ, "UW_LLM_BACKEND": backend})

    return run_eval_command(
        backends, settings, llm_for_backend, Path.cwd(), out, SystemClock(), SystemSleeper()
    )


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {value!r}") from None
    if number <= 0:
        raise argparse.ArgumentTypeError(f"must be positive, got {value!r}")
    return number


def _positive_usd(value: str) -> float:
    try:
        amount = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected dollars, got {value!r}") from None
    if amount <= 0:
        raise argparse.ArgumentTypeError(f"cost limit must be positive, got {value!r}")
    return amount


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
    commands.add_parser(
        PROBE_COMMAND,
        help="check this container cannot reach the internet or PyPI but can reach Ollama",
    )
    evaluate = commands.add_parser(
        EVAL_COMMAND, help="score every sample application on each backend (paid for openai)"
    )
    evaluate.add_argument(
        "--backend",
        action="append",
        choices=EVAL_BACKENDS,
        help="a backend to evaluate; repeat for more (default: all of them)",
    )
    evaluate.add_argument(
        "--repeats",
        type=_positive_int,
        default=DEFAULT_EVAL_REPEATS,
        help=f"runs per application per backend (default {DEFAULT_EVAL_REPEATS})",
    )
    evaluate.add_argument(
        "--max-cost-usd",
        type=_positive_usd,
        default=DEFAULT_MAX_COST_USD,
        metavar="USD",
        help="refuse to start if the worst-case cost is over this many dollars "
        f"(default {DEFAULT_MAX_COST_USD:.0f})",
    )
    merge = commands.add_parser(
        MERGE_COMMAND, help="one results table from eval legs run on different machines (free)"
    )
    merge.add_argument("legs", type=Path, nargs="+", help="results CSV files, own leg first")
    merge.add_argument(
        "--out",
        type=Path,
        default=RESULTS_MARKDOWN,
        help=f"where to write the table (default {RESULTS_MARKDOWN})",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    llm_factory: Callable[[float], LLMClient] = build_llm_from_environment,
    out: TextIO = sys.stdout,
    root_logger: logging.Logger | None = None,
    airgap_probe: Callable[[TextIO], int] = run_airgap_probe_from_environment,
    eval_command: EvalCommand = run_eval_from_environment,
) -> int:
    """Entry point. ``llm_factory(timeout)`` builds the model client; tests pass fakes.

    ``airgap_probe(out)`` runs the air-gap checks for ``uw probe-airgap`` (WEE-11).
    ``eval_command(backends, settings, out)`` runs ``uw eval`` (WEE-14).

    Logging is configured before anything else runs, so no line escapes redaction.
    """
    configure_logging(out, root_logger or logging.getLogger())
    args = _parser().parse_args(argv)
    if args.command == PROBE_COMMAND:
        return airgap_probe(out)
    if args.command == MERGE_COMMAND:
        return run_merge_command(args.legs, args.out, out)
    if args.command == EVAL_COMMAND:
        settings = EvalSettings(repeats=args.repeats, max_cost_usd=args.max_cost_usd)
        return eval_command(args.backend or list(EVAL_BACKENDS), settings, out)
    print(f"input_sha256 {input_sha256(args.application)}", file=out)
    application = load_application(args.application)
    llm = llm_factory(args.request_timeout)
    return run_intake(application, llm, out)

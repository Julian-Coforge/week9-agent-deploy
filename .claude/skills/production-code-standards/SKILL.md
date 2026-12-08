---
name: "production-code-standards"
description: "Apply Julian's production code standards (loose coupling, strict AAA tests, typed and clearly named code) when planning, writing or reviewing code in any project."
---

# Production code standards

Use these rules from milestone 0 of any project, in every prompt pack, and as the checklist for every code review. Flag each violation with file:line and a concrete fix.

This skill works in tandem with `fde-engineering-patterns`. This skill says where the boundaries must be (core, edges, adapters, prompts). That skill says which patterns a project needs, and its rule "pick the smallest set that addresses the forces" applies here too. Loose coupling is about what a module imports, not about how many files there are. When the two skills pull in different directions, keep the boundary and cut the extra files.

## 1. Loose coupling

- **Pure core.** Domain logic is plain functions or classes that take their data as arguments. No I/O, no clock, no globals inside them.
- **Thin edges.** Transport (MCP, HTTP, CLI) lives in one thin layer that validates input and calls the core. The core never imports the transport.
- **Inject dependencies.** LLM clients, clocks, storage, queues and network clients are passed in behind a small `typing.Protocol` or a callable. The real one is wired in the entry point only; tests pass fakes.
- **One adapter per vendor.** Provider SDK types (e.g. `anthropic.types.Message`) appear only in one adapter module. The rest of the code uses your own small dataclasses.
- **No cross-boundary imports.** A client (agent) never imports server-side modules. Shared constants go in a small shared module, or are read from the tool schema.
- **Prompts live in one place.** Every hard-coded LLM prompt (system prompts, user-message templates, few-shot examples, output schemas tied to a prompt) lives in a dedicated prompts module, e.g. `src/<package>/prompts/` with one Python file per agent or feature, or a single `prompts.py` for small projects. Calling code imports prompts by name and never contains prompt text inline. Reason: prompts change far more often than code, and having them in one place makes them easy to find, review, diff and tune without touching logic.
  - Each prompt is a named module-level constant (`INTAKE_SYSTEM_PROMPT`) or a small typed function that takes the variable parts as arguments and returns the final string (`build_intake_user_message(application: Application) -> str`). Use `str.format`/f-strings inside that function only; no string concatenation of prompts in calling code.
  - Each prompt carries a version constant (`INTAKE_PROMPT_VERSION = "intake-v3"`) that is bumped on every wording change and recorded in traces, so any output can be tied to the prompt that produced it.
  - Prompt modules hold text and builders only: no I/O, no SDK imports, no business logic.
  - Tests: unit-test each builder (variables substituted, required instructions present, no unfilled `{placeholders}`). Add a style-guard test that fails when a string literal that looks like a prompt (e.g. a multi-line string passed as `system=` or as message content) appears outside the prompts module.
- **Proportionate structure.** Split files at real boundaries (core vs edge, one external system, one agent), not at every class or function.
  - Group small adapters for the same kind of thing in one module (e.g. `SystemClock` and `SystemSleeper` in `adapters/system.py`; all in-memory mock sources in one file).
  - Keep one concern in one place: masking, routing or pricing each lives in a single module, not split across packages.
  - Do not create a module under about 40 lines unless it is a separate boundary (its own external system, its own port, or the composition root).
  - Add a subpackage only when it holds 3 or more substantial modules. Under about 3,000 lines of source, prefer flat modules (`ports.py`, `adapters.py`, `prompts.py`) and split them when they pass about 400 lines.
  - A port (`typing.Protocol`) needs a reason: a real dependency to swap, or a fake that tests need. No port with only one implementation and no fake.
- **Check:** for each module, list its imports. Any arrow that points from core to edge, or from client to server, is a finding. Also list modules under about 40 lines that are not a boundary, and one concern split across several files: each is a finding under "Proportionate structure".

## 2. Tests: Arrange-Act-Assert

Follow the `aaa-unit-testing` skill. In short:

- One behaviour and few asserts per test: one is the ideal, two or three are fine for one behaviour, four is the limit. Compare a whole value or a tuple when several fields form one behaviour.
- Names: `test_<unit>_<condition>_<expected>`.
- Visible Arrange / Act / Assert blocks. No `if` or loops in test bodies; use `pytest.mark.parametrize` with `ids=`.
- Fakes over mocks. Tests never call paid APIs; paid or slow tests are marked `slow`/`eval` and deselected by default (`addopts = -m 'not slow'`, `--strict-markers`).
- TDD: write the failing test first.
- Add an AST style-guard test that fails when any test breaks these rules, so the standard cannot drift.
- Cover normal cases, edge cases (boundaries, empty, malformed, unknown IDs) and failure paths.

## 3. Notation and readability

- Type hints on every function; `mypy --strict` clean.
- Names say what a thing is or does; no invented abbreviations.
- Docstrings say why, not what. Cite requirement or rule IDs (e.g. `R-REFRESH`, `C4`) in code and tests so each rule traces to its test.
- `ruff format` and `ruff check` clean.
- No secrets in code, logs or tests; keys only in a gitignored `.env`.

## 4. Pipeline

CI runs on every push and PR: format check, lint, mypy --strict, unit tests, integration tests with a coverage threshold, and a dependency audit (`pip-audit`). CI never calls paid APIs.

## Review output

For each finding: `path:line`, which rule above it breaks, and the fix. Flag any inline prompt text outside the prompts module as a finding under rule 1. Flag over-splitting (tiny modules, one concern across several files) under rule 1 too. End with a one-line verdict: loosely coupled and proportionate / AAA compliant / notation clean, or what blocks each.
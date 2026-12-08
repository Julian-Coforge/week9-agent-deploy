"""`make test-slow` reaches real local services but never a paid model (CLAUDE.md, Security).

Paid tests carry both `slow` and `eval` (aaa-unit-testing §5), so a plain `-m slow` would select
them and spend money whenever ANTHROPIC_API_KEY is set. These tests evaluate the Makefile's own
marker expression the way pytest does, so they check what the target selects, not how it is spelled.
"""

import shlex
from pathlib import Path

from _pytest.mark.expression import Expression

REPO_ROOT = Path(__file__).resolve().parents[2]


def _marker_expression(target: str) -> str:
    """The `-m` argument of the first recipe line under `target:` in the Makefile."""
    lines = (REPO_ROOT / "Makefile").read_text().splitlines()
    header = next(index for index, line in enumerate(lines) if line.startswith(f"{target}:"))
    arguments = shlex.split(lines[header + 1].strip())
    return arguments[arguments.index("-m") + 1]


def _selects(expression: str, marks: set[str]) -> bool:
    def has_mark(name: str, /, **_: str | int | bool | None) -> bool:
        return name in marks

    return Expression.compile(expression).evaluate(has_mark)


# ---------- make test-slow ----------
def test_make_test_slow_selects_tests_marked_slow() -> None:
    assert _selects(_marker_expression("test-slow"), {"slow"})


def test_make_test_slow_never_selects_paid_tests_marked_slow_and_eval() -> None:
    assert not _selects(_marker_expression("test-slow"), {"slow", "eval"})


def test_make_test_slow_never_selects_tests_marked_only_eval() -> None:
    assert not _selects(_marker_expression("test-slow"), {"eval"})

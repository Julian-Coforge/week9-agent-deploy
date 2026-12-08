"""Break the source one known way at a time and check that the tests notice.

Usage: python mutation_check.py [path/to/mutations.toml]   (default: ./mutations.toml)
Exit code 1 on a survivor, a stale mutation, or a setup problem. Needs Python 3.11+ and git.

Each mutation replaces one piece of text in one file, runs the test command, and puts the
file back. A mutation is killed when the tests fail and SURVIVED when they pass, which means
no test guards that behaviour. Every old text must appear exactly once, so a refactor that
moves it makes the check fail instead of silently testing nothing. The script refuses to
start unless the files it rewrites have no uncommitted changes.

mutations.toml, next to the code it names (paths are relative to that file):

    test_command = ["python", "-m", "pytest", "-x", "-q"]
    timeout_seconds = 600        # optional; a run that times out counts as killed

    [[mutation]]
    name = "discount applies to every order"
    file = "src/shop/pricing.py"
    old = "if total >= 100:"
    new = "if True:"
"""

import shlex
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import NamedTuple


class Mutation(NamedTuple):
    name: str
    file: str
    old: str
    new: str


class Config(NamedTuple):
    root: Path
    test_command: list[str]
    timeout: float
    mutations: list[Mutation]


def load(path: Path) -> Config:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    command = data["test_command"]
    return Config(
        root=path.resolve().parent,
        test_command=shlex.split(command) if isinstance(command, str) else list(command),
        timeout=float(data.get("timeout_seconds", 600)),
        mutations=[Mutation(m["name"], m["file"], m["old"], m["new"]) for m in data["mutation"]],
    )


def stale(config: Config) -> list[str]:
    """One line per mutation that cannot be applied exactly once, or that changes nothing."""
    found: list[str] = []
    for m in config.mutations:
        path = config.root / m.file
        count = path.read_text(encoding="utf-8").count(m.old) if path.is_file() else 0
        if count != 1:
            found.append(f"STALE     {m.name}: old text found {count} times in {m.file}")
        elif m.old == m.new:
            found.append(f"STALE     {m.name}: old and new text are the same")
    return found


def _tests_pass(config: Config) -> bool:
    try:
        result = subprocess.run(
            config.test_command,
            cwd=config.root,
            capture_output=True,
            check=False,
            timeout=config.timeout,
        )
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def _killed(config: Config, m: Mutation) -> bool:
    path = config.root / m.file
    original = path.read_bytes()
    try:
        path.write_text(original.decode("utf-8").replace(m.old, m.new), encoding="utf-8")
        return not _tests_pass(config)
    finally:
        path.write_bytes(original)


def _uncommitted(config: Config) -> str:
    files = sorted({m.file for m in config.mutations})
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", *files],
        cwd=config.root,
        capture_output=True,
        text=True,
        check=True,
    )
    return status.stdout


def main() -> None:
    config = load(Path(sys.argv[1] if len(sys.argv) > 1 else "mutations.toml"))
    if problems := stale(config):
        sys.exit("\n".join(problems))
    if changed := _uncommitted(config):
        sys.exit(f"commit or stash these first; the check rewrites them:\n{changed}")
    if not _tests_pass(config):
        sys.exit("the tests fail before any mutation; fix that first")
    survivors = 0
    for m in config.mutations:
        killed = _killed(config, m)
        survivors += not killed
        print(f"{'killed' if killed else 'SURVIVED':9} {m.name}", flush=True)
    sys.exit(1 if survivors else 0)


if __name__ == "__main__":
    main()

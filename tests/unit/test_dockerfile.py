"""Guards on the intake image, read from the Dockerfile so `make mutation` can break them.

The Dockerfile is parsed once into its instructions; every test asserts on those (PLAN.md §9).
"""

import json
import re
import shlex
from pathlib import Path
from typing import NamedTuple, cast

import pytest

DOCKERFILE = Path(__file__).resolve().parents[2] / "Dockerfile"
ROOT_USERS = {"", "root", "0"}
# A tag can be moved to a different image; a digest cannot.
DIGEST_PINNED = re.compile(r"@sha256:[0-9a-f]{64}$")
# Everything the image needs and nothing else, so `.env`, `.git` or `runs/` cannot be copied
# even if .dockerignore loses a line. Adding a path is a reviewed change to this set.
ALLOWED_COPY_SOURCES = {
    "pyproject.toml",
    "README.md",
    "src/",
    "data/applications/",
    "docs/test_input.json",
}
OS_PACKAGE_MANAGERS = {"apt", "apt-get", "apk", "dnf", "microdnf", "yum"}


class Instruction(NamedTuple):
    keyword: str
    argument: str


def _parse(text: str) -> tuple[Instruction, ...]:
    """Instructions in order, with continued lines joined and comment lines dropped."""
    logical: list[str] = []
    pending = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            pending += stripped.removesuffix("\\") + " "
            continue
        logical.append(pending + stripped)
        pending = ""
    if pending:
        logical.append(pending)
    return tuple(Instruction(*_keyword_and_argument(line)) for line in logical)


def _keyword_and_argument(line: str) -> tuple[str, str]:
    keyword, _, argument = line.partition(" ")
    return keyword.upper(), argument.strip()


def _arguments(instructions: tuple[Instruction, ...], keyword: str) -> list[str]:
    return [i.argument for i in instructions if i.keyword == keyword]


def _final_user(instructions: tuple[Instruction, ...]) -> str:
    """The user the container runs as; with no USER instruction Docker uses root."""
    users = _arguments(instructions, "USER")
    return users[-1].partition(":")[0] if users else "root"


def _unpinned_base_images(instructions: tuple[Instruction, ...]) -> list[str]:
    return [base for base in _arguments(instructions, "FROM") if not DIGEST_PINNED.search(base)]


def _words(argument: str) -> list[str]:
    """An instruction's words in exec (JSON array) or shell form, without `--flag` options."""
    words = (
        cast(list[str], json.loads(argument)) if argument.startswith("[") else shlex.split(argument)
    )
    return [word for word in words if not word.startswith("--")]


def _copied_sources(instructions: tuple[Instruction, ...]) -> set[str]:
    """Every source path of every COPY and ADD; the last word of each is the destination."""
    return {
        source
        for keyword in ("COPY", "ADD")
        for argument in _arguments(instructions, keyword)
        for source in _words(argument)[:-1]
    }


def _exec_form_entrypoint(instructions: tuple[Instruction, ...]) -> list[str] | None:
    """The final ENTRYPOINT as a JSON array, or None when absent or in shell form.

    Shell form runs under `/bin/sh -c`, so `uw` would not be PID 1 and would miss SIGTERM.
    """
    entrypoints = _arguments(instructions, "ENTRYPOINT")
    if not entrypoints or not entrypoints[-1].startswith("["):
        return None
    return cast(list[str], json.loads(entrypoints[-1]))


def _environment(instructions: tuple[Instruction, ...]) -> dict[str, str]:
    """Every `KEY=value` pair set by ENV, later settings winning."""
    pairs = (
        word.partition("=")
        for argument in _arguments(instructions, "ENV")
        for word in shlex.split(argument)
    )
    return {key: value for key, _, value in pairs}


def _package_manager_runs(instructions: tuple[Instruction, ...]) -> list[str]:
    """RUN commands that call an OS package manager, which would add shell tools to the image."""
    return [
        argument
        for argument in _arguments(instructions, "RUN")
        if OS_PACKAGE_MANAGERS & set(shlex.split(argument))
    ]


@pytest.fixture(scope="module")
def instructions() -> tuple[Instruction, ...]:
    return _parse(DOCKERFILE.read_text())


# ---------- user ----------
def test_dockerfile_final_user_is_not_root(instructions: tuple[Instruction, ...]) -> None:
    assert _final_user(instructions) not in ROOT_USERS


# ---------- base image ----------
def test_dockerfile_base_image_is_pinned_by_digest(instructions: tuple[Instruction, ...]) -> None:
    assert _unpinned_base_images(instructions) == []


# ---------- build context ----------
def test_dockerfile_never_copies_whole_context(instructions: tuple[Instruction, ...]) -> None:
    assert _copied_sources(instructions) == ALLOWED_COPY_SOURCES


# ---------- entrypoint ----------
def test_dockerfile_entrypoint_is_uw_in_exec_form(instructions: tuple[Instruction, ...]) -> None:
    assert _exec_form_entrypoint(instructions) == ["uw"]


# ---------- read-only root filesystem ----------
def test_dockerfile_disables_bytecode_writes(instructions: tuple[Instruction, ...]) -> None:
    assert _environment(instructions).get("PYTHONDONTWRITEBYTECODE") == "1"


# ---------- attack surface ----------
def test_dockerfile_installs_no_os_packages(instructions: tuple[Instruction, ...]) -> None:
    assert _package_manager_runs(instructions) == []

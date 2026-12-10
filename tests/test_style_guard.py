"""Guards the test and coupling standards so they cannot drift.

Rules enforced (aaa-unit-testing and production-code-standards skills):
- every test makes one to four assertions (an ``assert`` or a ``pytest.raises`` block);
- no ``if`` / ``for`` / ``while`` / ``try`` in a test body;
- every ``pytest.mark.parametrize`` passes ``ids=``;
- the core (``domain``, ``agents``, ``pipeline``, ``evaluation``) never imports an edge
  (``adapters``, ``cli``) or a vendor SDK (``anthropic``, ``boto3``);
- each vendor SDK is imported by exactly one adapter module (architecture-tests skill).
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEST_FILES = sorted((ROOT / "tests").rglob("test_*.py"))
CORE_FILES = sorted(
    path
    # The eval harness is core too: it gets its model client and clock injected (WEE-14).
    for package in ("domain", "agents", "pipeline", "evaluation")
    for path in (ROOT / "src" / "underwriting" / package).rglob("*.py")
)
FORBIDDEN_IN_CORE = (
    "underwriting.adapters",
    "underwriting.cli",
    "anthropic",
    "boto3",
    "botocore",
    # Any HTTP client or other vendor SDK in the core would bypass the LLMClient port.
    # Ollama is reached over HTTP, so the HTTP clients are forbidden too (WEE-5).
    "openai",
    "httpx",
    "httpx2",
    "requests",
    # The standard library's HTTP clients too: only an adapter may make a request (WEE-8).
    "urllib",
    "http.client",
)
# Everything that ships, found by a glob so a new file is covered the day it is added.
SHIPPED_FILES = sorted([*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")])
# One door per vendor SDK: only these files may import it (WEE-6, M1b). Swapping a vendor then
# touches one adapter. Adding an importer is a design change: update this table and PLAN.md.
SDK_OWNERS = {
    "openai": ["src/underwriting/adapters/openai_llm.py"],
    # Ollama has no SDK here: the adapter speaks its HTTP API with the standard library (WEE-8).
    # The air-gap probe makes its own requests to prove what the container can reach (WEE-11).
    "urllib": ["src/underwriting/adapters/ollama_llm.py", "src/underwriting/airgap_probe.py"],
    # Bedrock is called through boto3's bedrock-runtime client (M6). botocore carries its
    # config, exceptions and stubs, so it has the same single owner.
    "boto3": ["src/underwriting/adapters/bedrock.py"],
    "botocore": ["src/underwriting/adapters/bedrock.py"],
}
BRANCHING_NODES = (ast.If, ast.For, ast.While, ast.Try, ast.AsyncFor)
# One assert is the ideal; several are fine when they describe one behaviour.
# The guard can count asserts but not behaviours, so it only caps the count.
MAX_ASSERTIONS_PER_TEST = 4


def _file_id(path: Path) -> str:
    return str(path.relative_to(ROOT))


def _test_functions(path: Path) -> list[ast.FunctionDef]:
    tree = ast.parse(path.read_text())
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    ]


def _is_pytest_raises(item: ast.withitem) -> bool:
    call = item.context_expr
    return (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "raises"
    )


def _assertion_count(function: ast.FunctionDef) -> int:
    asserts = sum(isinstance(node, ast.Assert) for node in ast.walk(function))
    raises = sum(
        _is_pytest_raises(item)
        for node in ast.walk(function)
        if isinstance(node, ast.With)
        for item in node.items
    )
    return asserts + raises


def _is_exploding_fake_test(source_lines: list[str], function: ast.FunctionDef) -> bool:
    # A test proving "X is never called" asserts through a fake that raises
    # AssertionError. It has no assert of its own and marks the call with a
    # trailing "# raises if ..." comment, which ast drops, so read the source.
    body = source_lines[function.lineno - 1 : function.end_lineno]
    return any("# raises if" in line for line in body)


def _tests_with_wrong_assert_count(path: Path) -> list[str]:
    source_lines = path.read_text().splitlines()
    return [
        f.name
        for f in _test_functions(path)
        if not 1 <= _assertion_count(f) <= MAX_ASSERTIONS_PER_TEST
        and not (_assertion_count(f) == 0 and _is_exploding_fake_test(source_lines, f))
    ]


def _tests_with_branching(path: Path) -> list[str]:
    return [
        f.name
        for f in _test_functions(path)
        if any(isinstance(node, BRANCHING_NODES) for node in ast.walk(f))
    ]


def _is_parametrize(decorator: ast.expr) -> bool:
    return (
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr == "parametrize"
    )


def _names_ids(decorator: ast.expr) -> bool:
    return isinstance(decorator, ast.Call) and any(kw.arg == "ids" for kw in decorator.keywords)


def _parametrize_without_ids(path: Path) -> list[str]:
    return [
        function.name
        for function in _test_functions(path)
        for decorator in function.decorator_list
        if _is_parametrize(decorator) and not _names_ids(decorator)
    ]


def _package_of(path: Path) -> str:
    return ".".join(path.parent.relative_to(ROOT / "src").parts)


def _is_dynamic_import(call: ast.Call) -> bool:
    name = getattr(call.func, "attr", None) or getattr(call.func, "id", None)
    return (
        name in {"import_module", "__import__"}
        and bool(call.args)
        and isinstance(call.args[0], ast.Constant)
        and isinstance(call.args[0].value, str)
    )


def _absolute_module(node: ast.ImportFrom, package: str) -> str:
    # `from ..adapters import x` inside underwriting.agents is underwriting.adapters.
    if node.level == 0:
        return node.module or ""
    base = package.split(".")[: len(package.split(".")) - (node.level - 1)]
    return ".".join([*base, *([node.module] if node.module else [])])


def _imported_names(source: str, package: str) -> set[str]:
    """Every module the source imports, absolute, in every form Python allows."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            module = _absolute_module(node, package)
            names |= {module} | {f"{module}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Call) and _is_dynamic_import(node):
            names.add(ast.literal_eval(node.args[0]))
    return names


def _forbidden_imports(source: str, package: str) -> list[str]:
    """The FORBIDDEN_IN_CORE entries this source imports."""
    names = _imported_names(source, package)
    return [
        forbidden
        for forbidden in FORBIDDEN_IN_CORE
        if any(name == forbidden or name.startswith(f"{forbidden}.") for name in names)
    ]


def _module_package(path: Path) -> str:
    # Relative imports resolve against the package; scripts sit outside src and have none.
    return _package_of(path) if path.is_relative_to(ROOT / "src") else ""


def _imports_module(source: str, package: str, module: str) -> bool:
    """True when the source imports ``module`` or any submodule of it, in any form."""
    return any(
        imported == module or imported.startswith(f"{module}.")
        for imported in _imported_names(source, package)
    )


def _importers_of(module: str) -> list[str]:
    return [
        _file_id(path)
        for path in SHIPPED_FILES
        if _imports_module(path.read_text(), _module_package(path), module)
    ]


# ---------- test standard ----------
@pytest.mark.parametrize("path", TEST_FILES, ids=_file_id)
def test_style_every_test_has_one_to_four_assertions(path: Path) -> None:
    assert _tests_with_wrong_assert_count(path) == []


@pytest.mark.parametrize("path", TEST_FILES, ids=_file_id)
def test_style_no_branching_in_test_bodies(path: Path) -> None:
    assert _tests_with_branching(path) == []


@pytest.mark.parametrize("path", TEST_FILES, ids=_file_id)
def test_style_parametrize_always_names_ids(path: Path) -> None:
    assert _parametrize_without_ids(path) == []


# ---------- coupling standard ----------
@pytest.mark.parametrize("path", CORE_FILES, ids=_file_id)
def test_style_core_never_imports_edges_or_vendor_sdk(path: Path) -> None:
    assert _forbidden_imports(path.read_text(), _package_of(path)) == []


# ---------- one door per vendor SDK ----------
def test_only_the_openai_adapter_imports_the_openai_sdk() -> None:
    assert _importers_of("openai") == SDK_OWNERS["openai"]


def test_only_the_ollama_adapter_and_airgap_probe_import_urllib() -> None:
    assert _importers_of("urllib") == SDK_OWNERS["urllib"]


def test_only_the_bedrock_adapter_imports_boto3() -> None:
    assert _importers_of("boto3") == SDK_OWNERS["boto3"]


def test_only_the_bedrock_adapter_imports_botocore() -> None:
    assert _importers_of("botocore") == SDK_OWNERS["botocore"]


# ---------- the import scanner itself ----------
# An import form the scanner cannot see is an import it cannot forbid.
@pytest.mark.parametrize(
    ("source", "forbidden"),
    [
        ("import anthropic", "anthropic"),
        ("import boto3.session", "boto3"),
        ("from botocore.config import Config", "botocore"),
        ("from underwriting.adapters import ollama", "underwriting.adapters"),
        ("from underwriting import adapters", "underwriting.adapters"),
        ("from ..adapters import ollama", "underwriting.adapters"),
        ("from .. import cli", "underwriting.cli"),
        ("def build():\n    import anthropic", "anthropic"),
        ('importlib.import_module("underwriting.cli")', "underwriting.cli"),
        ('__import__("boto3")', "boto3"),
        ("import openai", "openai"),
        ("from httpx import Client", "httpx"),
        ("import httpx2", "httpx2"),
        ("import requests.adapters", "requests"),
        ("import urllib.request", "urllib"),
        ("from http.client import HTTPConnection", "http.client"),
    ],
    ids=[
        "import",
        "import_submodule",
        "from_submodule",
        "from_package_path",
        "from_parent_import_name",
        "relative_module",
        "relative_name",
        "inside_function",
        "import_module",
        "dunder_import",
        "openai",
        "httpx",
        "httpx2",
        "requests",
        "urllib",
        "http_client",
    ],
)
def test_import_scanner_sees_every_import_form(source: str, forbidden: str) -> None:
    assert _forbidden_imports(source, "underwriting.agents") == [forbidden]


@pytest.mark.parametrize(
    "source",
    [
        "import json",
        "from underwriting.domain import models",
        "from . import intake",
        "from ..domain import models",
        "import anthropic_tokenizer",
    ],
    ids=["stdlib", "core_absolute", "sibling", "core_relative", "similar_name"],
)
def test_import_scanner_allows_core_and_unrelated_imports(source: str) -> None:
    assert _forbidden_imports(source, "underwriting.agents") == []


# ---------- the assertion counter itself ----------
def test_assert_counter_when_test_has_no_assertion_reports_it(tmp_path: Path) -> None:
    sample = tmp_path / "test_sample.py"
    sample.write_text("def test_nothing() -> None:\n    value = 1\n")

    assert _tests_with_wrong_assert_count(sample) == ["test_nothing"]


def test_assert_counter_when_test_has_four_assertions_allows_it(tmp_path: Path) -> None:
    sample = tmp_path / "test_sample.py"
    sample.write_text(
        "def test_four() -> None:\n    assert 1\n    assert 2\n    assert 3\n    assert 4\n"
    )

    assert _tests_with_wrong_assert_count(sample) == []


def test_assert_counter_when_test_has_five_assertions_reports_it(tmp_path: Path) -> None:
    sample = tmp_path / "test_sample.py"
    sample.write_text(
        "def test_five() -> None:\n"
        "    assert 1\n    assert 2\n    assert 3\n    assert 4\n    assert 5\n"
    )

    assert _tests_with_wrong_assert_count(sample) == ["test_five"]


# ---------- the SDK-owner scanner itself ----------
@pytest.mark.parametrize(
    "source",
    [
        "import anthropic",
        "from anthropic import Anthropic",
        "import anthropic.types",
        "from anthropic.types import Message",
        "def build():\n    import anthropic",
        'importlib.import_module("anthropic")',
        '__import__("anthropic")',
    ],
    ids=[
        "import",
        "from",
        "submodule",
        "from_submodule",
        "inside_function",
        "import_module",
        "dunder_import",
    ],
)
def test_sdk_owner_scanner_sees_every_import_form(source: str) -> None:
    assert _imports_module(source, "underwriting", "anthropic") is True


@pytest.mark.parametrize(
    "source",
    ["import anthropic_tokenizer", "from underwriting.adapters import anthropic_llm"],
    ids=["similar_name", "adapter_module"],
)
def test_sdk_owner_scanner_ignores_similar_names(source: str) -> None:
    assert _imports_module(source, "underwriting", "anthropic") is False

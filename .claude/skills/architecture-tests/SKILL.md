---
name: "architecture-tests"
description: "Turn an architecture rule into a test that fails when the rule is broken: only one module imports an SDK, a layer never imports the one above it, nothing reaches into another package's private parts. Includes a meta-test that proves the scanner works. Use when a design rule lives only in a document or a review comment, or when the same boundary keeps being crossed."
---

# Architecture tests

A design rule in a document holds until the first busy afternoon. The same rule as a test
holds for good, and the failure tells the next person exactly which rule they crossed. This
skill turns boundary rules into fast tests in the normal suite.

## The rules

1. **One rule, one test, named as the rule.** `test_only_the_payments_adapter_imports_the_stripe_sdk`. The failure message is the documentation.
2. **Read the source, do not run it.** Parse the files and inspect imports. The test needs no network, no app startup, and runs in milliseconds.
3. **Declare the rule as data.** A small table of "this thing may only be used by these files" at the top of the test file. Adding a rule is adding a row.
4. **Assert the exact allowed set.** `importers == [adapter]`, not "the adapter is among the importers". Equality fails when a new importer appears.
5. **Prove the scanner sees every form.** A meta-test feeds it each way the language can import and checks each is found. An import the scanner cannot see is an import it cannot forbid.
6. **Scan everything that ships.** Source and scripts, found by a glob, so a new file is covered the day it is added.
7. **No exception list inside the test.** If a second file really needs the import, the design changed. Update the table and the design document in the same change.

## Detect first

Read the design documents, the agent instructions file and recent review comments for rules
of the form "only X may", "never import", "must go through". Check whether the repo already
has a tool for this (`import-linter`, `dependency-cruiser`, `eslint-plugin-boundaries`,
ArchUnit, `depguard`, `go-arch-lint`). If it does, add the rule there. If not, a
hand-written test is short and has no dependency.

## Rules worth encoding

- **One door to an external SDK.** Only the adapter module imports it. Swapping vendors then touches one file.
- **Layer direction.** Domain code never imports web, database or CLI code.
- **No private reach-in.** Nothing outside a package imports its underscore-prefixed or `internal` names.
- **Tests do not import other tests.** Shared helpers live in the shared setup file.
- **No forbidden call in a zone.** No `print` in library code, no environment reads outside the config module, no raw SQL outside the repository layer.
- **Docs match output.** A documented example or table is compared with what the code produces.

## A hand-written import test

Python, standard library only:

```python
ROOT = Path(__file__).resolve().parent.parent
SDK_OWNERS = {"stripe": "src/shop/payments.py", "boto3": "src/shop/storage.py"}

def _is_dynamic_import(call: ast.Call) -> bool:
    name = getattr(call.func, "attr", None) or getattr(call.func, "id", None)
    literal = bool(call.args) and isinstance(call.args[0], ast.Constant)
    return name in {"import_module", "__import__"} and literal

def _imported_modules(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and _is_dynamic_import(node):
            found.add(node.args[0].value.split(".")[0])
    return found

@pytest.mark.parametrize("sdk", SDK_OWNERS, ids=str)
def test_sdk_is_imported_only_by_its_adapter(sdk):
    files = [*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]
    importers = [f for f in files if sdk in _imported_modules(f.read_text())]

    assert importers == [ROOT / SDK_OWNERS[sdk]]
```

The meta-test, one case per import form:

```python
@pytest.mark.parametrize(
    "source",
    ["import stripe", "from stripe import Charge", "import stripe.error",
     'importlib.import_module("stripe")', '__import__("stripe")'],
    ids=["import", "from", "submodule", "import_module", "dunder_import"],
)
def test_import_scanner_sees_every_import_form(source):
    assert "stripe" in _imported_modules(source)
```

In TypeScript the same test walks the files with the compiler API or a regex over
`import ... from`, `require(...)` and `import(...)`, and the meta-test covers those three
forms. In Go, `go list -deps` or `go/parser` gives the import list directly.

## When a rule fails

Fix the code, not the test. Move the call behind the allowed module. Change the table only
when the design itself has changed, and say so in the commit body.

## Review checklist

1. Is each written architecture rule backed by a test or a tool rule?
2. Does each test compare against the exact allowed set?
3. Is there a meta-test covering every import form of the language, including dynamic ones?
4. Do the scanned paths come from a glob, covering scripts as well as source?
5. Did the diff widen an allowed set? Is the design document updated with it?

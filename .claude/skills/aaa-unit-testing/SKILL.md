---
name: "aaa-unit-testing"
description: "Write or review tests using Arrange-Act-Assert with few asserts per test, behaviour-describing names, fakes over mocks, fast/slow markers and strict xfail. Use when writing, reviewing or refactoring tests."
---

# Arrange-Act-Assert unit testing

The rules apply in any language; the examples and tool names are pytest.

Apply when writing new tests, reviewing a test diff, or driving TDD (write the next failing test, then the minimal code).

## The ten rules

1. **One behaviour per test. Few asserts per test.** One `assert` is the ideal and two or three are fine when they describe one behaviour (a value and its side effect, say). Four is the most a style checker should allow. If the asserts describe two behaviours, it is two tests.
2. **The name is the specification.** `test_<unit>_<condition>_<expected>`. A reader must know what broke from the name alone, without opening the file.
3. **Arrange, Act, Assert are visibly separate.** Blank line between phases when there is more than one line of setup. One-line form is allowed only for pure functions with inline inputs.
4. **Fakes over mocks for external services.** Inject dependencies as plain callables (embedder, scorer, LLM, clock, HTTP client). Pass a small deterministic fake. No patching of module internals.
5. **Fast by default, slow by marker.** Anything that loads a model, hits the network, or costs money is marked `slow` (and `eval`/`paid` if billed). The default CI stage runs `-m "not slow"` in seconds.
6. **Known bugs are `xfail(strict=True)` with a reason.** Never skip or delete a test to get green. Strict means the suite fails the day the bug is fixed, so the marker gets removed.
7. **Deterministic or it does not ship.** No real time, randomness, network or shared state in fast tests. Each test builds its own isolated resources.
8. **Test edges deliberately.** Empty input, size boundary, oversized `k`, duplicate calls (idempotency), invalid input raises, input not mutated.
9. **Shared data at module top, named in CAPS; helpers prefixed `_`.** Tests read like sentences over named fixtures.
10. **Group by unit** with section comments (`# ---------- search ----------`), fast tests first, slow tests last.

---

## 1. Few asserts per test

Split by observable behaviour, not by assert count. A test that checks one behaviour with two or three closely related asserts is fine. A test that checks two behaviours is two tests, even if it has two asserts.

Good: four tests, one fact each. A failure names the exact broken field.

```python
DOC = "---\npolicy_id: FIN-204\nversion: \"1.4\"\n---\n# Expenses\n## Meals\nCap is $50 per day."

def test_chunk_document_attaches_section_name():
    assert chunk_document(DOC, source="expenses-v1.4.md")[0]["section"] == "Meals"

def test_chunk_document_attaches_source():
    assert chunk_document(DOC, source="expenses-v1.4.md")[0]["source"] == "expenses-v1.4.md"

def test_chunk_document_attaches_policy_id():
    assert chunk_document(DOC, source="expenses-v1.4.md")[0]["policy_id"] == "FIN-204"

def test_chunk_document_attaches_version():
    assert chunk_document(DOC, source="expenses-v1.4.md")[0]["version"] == "1.4"
```

Weaker: one test, four asserts on four unrelated fields. The first failure hides the other three. Compare a whole value instead, or split by field when each field is its own behaviour.

```python
def test_chunk_document():
    c = chunk_document(DOC, source="expenses-v1.4.md")[0]
    assert c["section"] == "Meals"
    assert c["source"] == "expenses-v1.4.md"
    assert c["policy_id"] == "FIN-204"
    assert c["version"] == "1.4"
```

### Ways to keep asserts few

- **Compare a whole value** when the behaviour *is* the whole value: `assert parse_frontmatter(md) == ({}, md)`; `assert [r["id"] for r in ranked] == ["c", "b", "a"]`.
- **Project then compare**: `assert [s["section"] for s in split_sections(MD)] == ["PTO Policy", "Accrual", "Carryover"]`.
- **Set membership** for order-independent results: `assert {m["source"] for m in metas} == {"a.md", "b.md"}`.
- **Parametrize** to run one assert over many cases (see section 8).
- `all(...)` / `any(...)` is acceptable for invariants (`no chunk exceeds size`) but the failure message is weak. Prefer a list comparison when the data is small.

### Exception and "must not be called" tests

`pytest.raises` counts as the assert:

```python
def test_chunk_text_rejects_overlap_not_smaller_than_size():
    with pytest.raises(ValueError):
        chunk_text("a b c", size=3, overlap=3)
```

For "dependency is never called", use an exploding fake. Make the intent explicit in the fake's message and a comment:

```python
def _exploding_llm(prompt):
    raise AssertionError("LLM should not be called when nothing was retrieved")

def test_answer_with_no_results_does_not_call_llm():
    answer("q", [], _exploding_llm)  # raises if llm_fn is called
```

Pair it with a separate test for the return value (`test_answer_with_no_results_says_it_could_not_find`). Never fold both into one test.

## 2. Names

Pattern: `test_<unit>_<condition>_<expected>`. Condition may be omitted when it is the default happy path. Use domain words, not implementation words.

| Good (from the suite) | Why it works |
|---|---|
| `test_chunk_text_no_extra_chunk_when_window_reaches_end` | boundary and outcome both named |
| `test_add_chunks_twice_updates_instead_of_ignoring` | states the upsert contract and the wrong alternative |
| `test_keyword_search_rare_term_outranks_repeated_common_term` | explains the IDF behaviour in English |
| `test_rrf_fuse_item_in_both_lists_beats_item_top_of_one` | a reader learns the algorithm from the name |
| `test_rerank_does_not_mutate_input_results` | names the side effect that must not happen |
| `test_search_with_k_larger_than_collection_returns_all` | edge condition plus result |

| Weak | Better |
|---|---|
| `test_parse_request_defaults` | `test_parse_request_missing_fields_uses_hybrid_k3_no_rerank` |
| `test_chunk_text_nothing_lost` | `test_chunk_text_last_chunk_ends_with_last_word` |
| `test_retrieve_hybrid_returns_k_results` asserting `len == 1` | fine, but keep `k` in the body matching the name |
| `test_chunk_document` / `test_search_works` | never: says nothing about behaviour |

Rules of thumb:
- If the name needs "and", split the test.
- The name must still be true if the implementation is rewritten.
- Read the test list (`pytest --collect-only -q`) aloud. It should read as the unit's spec.

## 3. Visible AAA

Multi-step tests: blank line between Arrange, Act and Assert.

```python
def test_add_chunks_twice_updates_instead_of_ignoring(collection, fake_embed):
    add_chunks(collection, CHUNKS, fake_embed)
    edited = [{**CHUNKS[0], "chunk": "Cap is $75 per day."}]

    add_chunks(collection, edited, fake_embed)

    assert collection.get(ids=["a.md::Meals::0"])["documents"][0] == "Cap is $75 per day."
```

Pure function with inline input: one line is fine, Act sits inside the assert.

```python
def test_tokenize_keeps_hyphenated_ids_whole():
    assert tokenize("See FIN-204.") == ["see", "fin-204"]
```

When the Act result is unpacked, name the result and discard the rest with `_`:

```python
def test_parse_frontmatter_returns_body_after_fence():
    md = "---\npolicy_id: FIN-204\n---\n# Expenses\nBody."

    _, body = parse_frontmatter(md)

    assert body == "# Expenses\nBody."
```

If Arrange grows past ~5 lines, move it to a fixture or `_helper` (`_write_two_docs(tmp_path)`, `_stored_metadata(collection, id)`). Logic (`if`, loops) never belongs in a test body.

## 4. Fakes over mocks

Design production code so external services are injected as callables. Then tests pass tiny deterministic fakes.

Fake catalogue:

| Kind | Purpose | Example |
|---|---|---|
| **Fake** | deterministic stand-in with real behaviour | embedder that counts vocab words; scorer that counts a keyword |
| **Stub** | fixed return value | `_fake_llm = lambda p: "The cap is $70 [1]."` |
| **Spy** | records calls for one assert | `seen.extend(pairs)` then `assert seen[0] == (q, chunk)` |
| **Exploding fake** | proves a call never happens | raises `AssertionError` with a reason |

Deterministic embedder fake (predictable distances, no model download):

```python
VOCAB = ["cap", "economy"]

def _fake_embed(texts):
    # one dimension per vocab word, plus constant 1.0 so no vector is all zeros
    return [[float(t.lower().count(w)) for w in VOCAB] + [1.0] for t in texts]
```

Spy (records, then one assert):

```python
def test_rerank_passes_query_chunk_pairs_to_scorer():
    seen = []
    def spy(pairs):
        seen.extend(pairs)
        return [0.0] * len(pairs)

    rerank("my question", RESULTS, spy)

    assert seen[0] == ("my question", "Purpose and scope of expenses.")
```

**Prove the fake reproduces the real problem.** When a test claims feature X fixes failure Y, add a sanity test that shows Y happens without X, using the same fixture:

```python
def test_vector_only_misses_exact_id_match(collection, fake_embed):
    # Sanity check of the fixture: this is the failure hybrid fixes.
    add_chunks(collection, HYBRID_CHUNKS, fake_embed)
    assert search(collection, QUERY, fake_embed, k=1)[0]["id"] == "a.md::Meals::0"

def test_hybrid_search_ranks_exact_id_match_first(collection, fake_embed):
    add_chunks(collection, HYBRID_CHUNKS, fake_embed)
    assert hybrid_search(collection, QUERY, fake_embed, k=1)[0]["id"] == "a.md::Receipts::0"
```

Comment above fixture data *why* it produces the outcome ("fake embedder counts substrings, so 'caps' looks like 'cap'").

Use `unittest.mock` / `patch` only for code you cannot change to accept injection, and never assert on call counts when a return value assert would do.

## 5. Fast vs slow markers

Register markers so typos fail loudly (`--strict-markers`):

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "--strict-markers"
markers = [
    "slow: loads a real model or external resource (deselect with -m 'not slow')",
    "eval: calls a paid API; skipped when the key is not set",
]
```

- Each fast unit test gets a slow twin that checks the same behaviour against the real dependency, once: `test_real_embedder_retrieves_semantically_related_chunk`. Prefix `test_real_` so the name says it.
- Paid tests: `slow` + `eval` + `skipif(not os.environ.get("API_KEY"), reason=...)`. Run CI with `-rs` so skip reasons are visible.
- Expensive setup in slow tests: `@pytest.fixture(scope="module")`, and cache per-input results so N asserts over one answer cost one API call.
- CI runs two stages: `pytest -m "not slow"` (gate, seconds), then `pytest -m slow -rs`.

## 6. Strict xfail for documented known issues

```python
@pytest.mark.slow
@pytest.mark.xfail(strict=True, reason="Planted data issue: superseded expense v1.4 is still indexed and retrieved")
@pytest.mark.parametrize("item", EXPENSE, ids=_qid)
def test_superseded_policy_is_not_retrieved(retrieve, item):
    assert all(r.get("status") != "superseded" for r in retrieve(item["question"]))
```

- The test asserts the **desired** behaviour, not the current bug.
- `reason` names the issue (ticket id in enterprise repos).
- `strict=True` turns an unexpected pass (XPASS) into a failure, forcing marker removal when fixed.
- Never `skip` a known bug. Skip is only for missing environment (no key, wrong OS).

## 7. Determinism and isolation

- Each test gets fresh state: `tmp_path` for files; unique names for shared in-process stores (`create_collection(f"test-{uuid.uuid4().hex}")`), with a comment explaining why.
- No real clock, randomness or network in fast tests. Inject a clock; seed or fake randomness.
- Floats: `pytest.approx(1 / 61)`, never `==`.
- Type contracts as one assert: `assert isinstance(result[0]["score"], float)`.
- Tests must pass in any order and in parallel (`pytest -p randomly`, `-n auto`).
- Normalise known noisy output before asserting (case, curly apostrophes) and comment why.

## 8. Edge-case checklist per unit

For each public function, consider one test each for:

- [ ] happy path, one field per test
- [ ] empty input returns empty / zero and does not call dependencies
- [ ] exact boundary (window reaches end, `k == len`)
- [ ] over-large parameter (`k` > collection, `top_n` > results)
- [ ] invalid input raises the documented error
- [ ] repeat call is idempotent (no duplicates, updates not ignored)
- [ ] input not mutated
- [ ] alternate input types accepted (`str` vs `Path`)
- [ ] metadata / fields preserved through the transform
- [ ] irrelevant inputs ignored (non-markdown files)

### Parametrize for data-driven cases

One assert, many cases, readable ids:

```python
def _qid(item):
    return item["question"][:45]

@pytest.mark.parametrize("item", ANSWERABLE, ids=_qid)
def test_expected_section_exists_in_corpus(item):
    # Guards against typos in the eval set silently making recall tests unpassable
    text = (DOCS_DIR / item["expected_source"]).read_text()
    assert item["expected_section"] in {c["section"] for c in chunk_document(text, item["expected_source"])}
```

Always pass `ids=`; default ids (`item0`, `item1`) are useless in CI logs.

**Guard your test data.** When tests depend on a dataset (eval set, fixtures file), add fast tests that the data itself is valid (sizes, required cases present, references resolve).

## 9. File layout

```python
"""Docstring only in conftest: explain fixtures."""
imports

CAPS_SHARED_DATA = [...]          # module-level test data

def _helper(...): ...             # underscore helpers / fakes

# ---------- unit_a ----------
def test_unit_a_...(): ...

# ---------- unit_b ----------
def test_unit_b_...(): ...

# ---------- real dependency (slow) ----------
@pytest.mark.slow
def test_real_...(): ...
```

Shared fakes and isolated resources live in `conftest.py` as fixtures. Keep fast tests above slow ones; don't append new fast tests below the slow section.

## Review checklist

When reviewing a test diff, flag:

1. Asserts that describe more than one behaviour, or more than four in one test (suggest the split, with names). Two or three asserts on one behaviour are fine.
2. Name lacks condition or expected outcome, or contains "and" / "works" / "correct".
3. No visible phase separation in a multi-step test.
4. `patch()` of internals where an injected fake would do.
5. Model, network or paid call without `slow` / `eval` marker.
6. `skip` used for a known bug; `xfail` without `strict=True` or reason.
7. Shared mutable state, real time, randomness, float `==`.
8. Missing edge cases from section 8.
9. Parametrize without `ids`.
10. Logic in test bodies (`if`, `for` building expectations).

## TDD loop with this skill

1. Pick the next behaviour from the edge-case checklist.
2. Write its name first. If you can't name it in `unit_condition_expected` form, the behaviour is unclear.
3. Write Arrange / Act / Assert, with as few asserts as the behaviour needs. Run it; confirm it fails for the right reason.
4. Write the minimum code to pass. Run fast suite (`-m "not slow"`).
5. Refactor; tests stay green.
6. When the unit is done, add one `test_real_` slow twin against the real dependency.
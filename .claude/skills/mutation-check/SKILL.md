---
name: "mutation-check"
description: "Prove the tests guard the behaviour that matters by breaking the source one known way at a time and checking the suite fails. Hand-declared mutations, a stale check, and a bundled runner for any language. Use when adding a guardrail or business rule, when coverage is high but trust in the tests is low, or when setting up a quality gate."
---

# Mutation check

Coverage says a line ran. It does not say a test would fail if the line were wrong. This skill
keeps a short, hand-written list of ways to break the code and fails the build when a break
goes unnoticed.

Use it for the rules that must never silently stop working: guardrails, limits, permission
checks, money maths, retry and fallback order. It is not a full mutation-testing tool and
should stay small enough to run in under a minute or two.

## The rules

1. **Declare mutations by hand.** Each one is a named, deliberate break of one behaviour you care about. A generated list is slow and mostly noise.
2. **Name the behaviour, not the edit.** "discount applies to every order", not "changed >= to True". A survivor's name should tell the reader what is unguarded.
3. **One mutation breaks one thing.** If it breaks two, a test for either kills it and the other stays unguarded.
4. **The old text appears exactly once.** A refactor that moves or rewrites it must fail the check, not leave a mutation that silently tests nothing.
5. **A survivor is a missing test.** Write the test, watch it kill the mutation. Never delete the mutation to get green.
6. **Every new guardrail adds a mutation.** Same branch, right after the rule and its tests.
7. **Run it against the fast suite only.** No network, no paid calls. Stop at first failure (`-x`, `--bail`) so each run is short.
8. **Run it in CI after the tests pass**, as its own job.

## Set it up

Detect first: find the test runner and its fail-fast flag from the repo's own config.

Copy `mutation_check.py` from this skill's folder into the repo (for example `scripts/`), so
CI and other people can run it. It needs Python 3.11+ and git, and nothing else, whatever
language the repo is in. Then write `mutations.toml` at the repo root:

```toml
test_command = ["npx", "vitest", "run", "--bail=1"]
timeout_seconds = 300        # optional, default 600; a timeout counts as killed

[[mutation]]
name = "discount applies to every order"
file = "src/pricing.ts"
old = "if (total >= 100) {"
new = "if (true) {"

[[mutation]]
name = "retry gives up one attempt early"
file = "src/retry.ts"
old = "attempt <= MAX_ATTEMPTS"
new = "attempt < MAX_ATTEMPTS"
```

Use TOML literal strings (`'...'` or `'''...'''`) when the text has quotes or backslashes.

```
python scripts/mutation_check.py            # reads ./mutations.toml
python scripts/mutation_check.py path/to/mutations.toml
```

Output is one line per mutation, `killed` or `SURVIVED`, and exit code 1 on any survivor.
`STALE` means the old text was found zero or several times; fix the mutation.

The runner refuses to start if a file it will rewrite has uncommitted changes, and restores
each file after its run. If it is killed hard mid-run, `git checkout -- <file>` puts it back.

## Choosing mutations

Start with five to ten. Good candidates:

- A boundary flipped: `>=` to `>`, an off-by-one in a limit or a retry count.
- A guard removed or made always true or always false.
- A safe default swapped for an unsafe one.
- Two steps reordered where order matters (check before use, validate before save).
- A fallback or error path that returns success.
- A field dropped from what is written, logged or sent.

Skip mutations that only change messages, formatting or performance. Skip anything a type
checker or compiler already rejects.

## Keep it honest

Add a fast test that loads `mutations.toml` and asserts no mutation is stale, so a refactor
is caught in seconds by the normal test run and not minutes later in the mutation job.

## Review checklist

1. Does each new guardrail or rule in the diff have a mutation?
2. Does each mutation name say which behaviour is lost?
3. Was a mutation removed or weakened to get green? Restore it and write the test.
4. Does the test command run only fast, offline tests and stop at first failure?
5. Is the check wired into CI after the test job?

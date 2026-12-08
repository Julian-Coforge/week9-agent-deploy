---
name: "strict-gates"
description: "Set up or tighten a repo's automatic quality gates: lint, format, strict types, warnings as errors, a branch-coverage floor, pinned dependencies, pre-commit hooks and CI ordered fast to slow, with a written reason on every exception. Use when starting a repo, when checks are missing or loose, or when adopting gates in an existing codebase without a big-bang cleanup."
---

# Strict gates

A rule that is only written down gets broken. A rule a tool checks on every commit does not.
This skill puts the repo's standards into tools, makes them strict, and makes every exception
visible and explained.

## The rules

1. **One command line runs every gate.** Put it in the README or the agent instructions file. CI runs the same commands, so "passes locally" and "passes in CI" mean the same thing.
2. **Strict by default, loosened by exception.** Turn on the strict mode and remove exceptions one by one. Do not start loose and hope to tighten later.
3. **Every exception has a reason next to it.** An ignore in config or inline carries a comment saying why, and names the specific rule it silences. Forbid blanket ignores.
4. **Warnings are errors.** In the compiler, the linter and the test run. A warning nobody acts on hides the one that matters.
5. **Gates cover tests and scripts too.** Lint and type-check everything that is committed, not only the main source folder.
6. **Coverage has a floor, measured on branches where the tool can.** Set it at today's measured value, with a dated comment. It only moves up.
7. **Dependencies are pinned for CI.** A lock or constraints file, with a note on how to refresh it. A bot proposes updates.
8. **CI runs fastest first.** Lint, format, types, then tests, then anything slow. A typo should fail in seconds.
9. **Hooks catch what must never be committed.** Commits to the default branch, secrets and key files, very large files. Hooks are per clone, so protect the default branch on the server as well.
10. **Editor and CI agree.** Pin tool versions and modes in the repo's config so the editor does not show different errors from CI.

## Detect first

Read the repo before changing it: the language and package manager, the config files already
present, the CI workflow, any hook config, and what the README says to run. Run each existing
gate and record whether it passes. Use the tools the repo already has. Add a tool only for a
gate that is missing.

| Gate | Python | TypeScript | Go | Rust |
| --- | --- | --- | --- | --- |
| Lint | `ruff check` | `eslint` | `golangci-lint` | `clippy -D warnings` |
| Format | `ruff format --check` | `prettier --check` | `gofmt -l` | `cargo fmt --check` |
| Types | `mypy --strict`, `pyright` | `tsc --noEmit`, `"strict": true` | compiler, `go vet` | compiler |
| Tests as errors | `filterwarnings = ["error"]`, `--strict-markers`, `xfail_strict` | fail on `console.error`, no `.only` | `-race` | `#![deny(warnings)]` in CI |
| Coverage floor | `fail_under`, `branch = true` | `coverageThreshold` with `branches` | `go test -cover` plus a check (statements only) | `cargo llvm-cov --fail-under-lines` |
| Pins | lock or constraints file | lockfile, `npm ci` | `go.sum` | `Cargo.lock` |

## New repo

Add every gate before the first feature. It costs minutes on an empty repo and days later.

## Existing repo: ratchet, do not rewrite

A repo with a thousand findings cannot turn everything on at once. Never mix a mass cleanup
with behaviour changes.

1. **Measure.** Run each gate in its strict mode and count findings per rule.
2. **Turn on what already passes.** Enforce it in CI today.
3. **Baseline the rest.** Record today's failures so they are allowed and new ones are not: a per-file ignore list with a dated comment, the tool's own baseline file, or the coverage floor at today's number.
4. **Auto-fix in its own commit.** Formatter and safe lint fixes, with no hand edits mixed in, so the diff can be skimmed and reverted.
5. **Pay down by rule or by folder.** One rule or one folder per branch. Remove its baseline entry in the same change.
6. **The baseline only shrinks.** Adding to it needs a reason in review.

## Exceptions

A good exception names one rule, covers the smallest scope, and says why:

```toml
[tool.ruff.lint.per-file-ignores]
"tests/*" = ["S101"]   # asserts are the point of a test file
```

```ts
// eslint-disable-next-line no-await-in-loop -- requests must be sent in order
```

Make the tools reject the bad forms: a bare `# type: ignore`, `# noqa` or `eslint-disable`
with no rule named, `@ts-ignore` where `@ts-expect-error` would do, `any` with no comment.
Most tools have a switch for this: ruff's `PGH004`, mypy's `ignore-without-code`, and
`eslint-comments/require-description` with `no-unlimited-disable`.

## Review checklist

1. Can a newcomer run every gate with one documented line, and does CI run the same commands?
2. Does every ignore name a rule and give a reason?
3. Did the diff add an ignore, lower a threshold or add to a baseline? Ask why the code was not fixed.
4. Are tests and scripts linted and type-checked as well as the source?
5. Does CI install from the pinned file and run the cheap gates first?
6. Do hooks block commits to the default branch and files that hold secrets?

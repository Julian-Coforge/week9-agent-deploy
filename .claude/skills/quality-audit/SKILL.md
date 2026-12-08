---
name: "quality-audit"
description: "Audit any repo's code-quality mechanisms without changing it: gates, test isolation, test style, mutation checks, architecture tests and change history. Reports the gaps ranked by payoff, each with the skill that closes it. Use when joining or reviewing a repo, when asked how to improve code quality, or before choosing which quality work to do first."
---

# Quality audit

Find out which quality rules in a repo are enforced by something that runs, which are only
written down, and which are missing. Report the gaps in the order worth fixing. This skill
changes nothing you would commit: no edits, no installs, no commits. Tool caches are the only
thing it may leave behind.

The test for every item is the same: **what fails if someone breaks this rule?** A CI job, a
test or a hook is a strong answer. A sentence in a document is a weak one. Nothing is a gap.

## Method

1. **Detect the stack.** Language, package manager, test runner, CI system, hook config, and the documented check commands. Read the README, the agent instructions file and the CI workflow.
2. **Run what exists.** Run each documented gate and the default test run. Record pass or fail and the time taken. Skip anything marked slow, paid or live, and any check that rewrites source files (a mutation run, a formatter without its check flag). In a repo with no network guard, unset exported credentials for the test command before running it.
3. **Check each area below.** Gather evidence from files and command output, not from what the docs claim.
4. **Rate each area.** Enforced, partial, written only, or missing.
5. **Rank the gaps** and report.

## Areas

Each area names the skill that closes its gaps. Read that skill for the full standard.

### 1. Gates (`strict-gates`)

- Is there one documented line that runs every check, and does CI run the same?
- Lint, format check, and type checking in strict mode? Over tests and scripts too?
- Are warnings errors? Count the ignores: how many name a rule and give a reason?
- Is there a coverage floor, and is it on branches?
- Are dependencies pinned for CI? Does CI run cheap checks first?
- Do hooks block commits to the default branch and secret files? Hooks are per clone and server-side branch protection is not visible from the repo, so report this as configured, not as enforced.

### 2. Test isolation (`test-isolation`)

- Can a default test open a network connection or read a real key? Look for a guard, then look for the test of the guard.
- Are external services behind one interface and passed in, or patched in tests? Count the uses of mock and patch, leaving out the guard's own.
- Do tests sleep or read the real clock, other than where elapsed time is the behaviour under test?
- Are slow tests marked, excluded by default, and skipped with a named reason?

### 3. Test style (`aaa-unit-testing`)

- Read twenty test names. Do they say unit, condition and expected result?
- Sample ten tests. One behaviour each? Arrange, act and assert visibly apart? Logic in the test body?
- Are edge cases and "must not happen" cases tested, or only the happy path?
- Any skipped or commented-out tests? Any non-strict expected failures?

### 4. Test strength (`mutation-check`)

- Is there any mutation check: a mutations file, a script with its own list, or a mutation-testing tool? Is it in CI?
- If not, and the user agrees, try three by hand in a throwaway copy of the repo (a scratch clone, never the working tree): flip a boundary, remove a guard, swap a default. Run the fast tests after each and report which survived.

### 5. Architecture (`architecture-tests`)

- List the design rules written in docs and instructions: "only X may", "never import", "must go through".
- For each, is there a test or tool rule? Check the rule actually holds today with a search.

### 6. Change history (`change-discipline`)

- Read the last thirty commits. Small? One purpose each? Do subjects describe behaviour?
- Do behaviour commits include tests? Pick two bug fixes and check for a test in the same commit.
- Are there direct commits to the default branch? `git log --first-parent --no-merges origin/<default>` lists them; use the remote branch, since a local one may be stale. Generated or secret-looking files in the tree?

## Ranking

Order gaps by what they protect against, cheapest first within each level:

1. **Real harm possible now.** Tests that can spend money or touch live systems, secrets committable, no CI at all.
2. **Bugs pass unnoticed.** No tests on core rules, surviving mutations, checks that exist but do not run in CI.
3. **Rules that will erode.** Architecture or style rules written but not enforced, loose type checking, unexplained ignores.
4. **Friction.** Slow default run, no single check line, noisy history.

## Report

Lead with a three-line summary: the overall state, the single most valuable fix, and what is
already strong. Then one table:

| Area | State | Evidence | Gap | Fix with |
| --- | --- | --- | --- | --- |
| Test isolation | partial | slow tests are marked; a default test reached `api.example.com` | no network guard | `test-isolation` |

Then the ranked list of gaps, each with a size guess (an hour, a day, more). Label each
finding as measured (you ran it), read (you saw it in a file) or inferred. Say what you could
not check and why. Credit what is done well, so it is not undone by the fixes.

Propose each fix as its own branch. Do not start fixing in the audit.

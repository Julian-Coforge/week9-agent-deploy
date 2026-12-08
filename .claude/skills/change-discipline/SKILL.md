---
name: "change-discipline"
description: "Keep changes small, single-purpose and reviewable: one purpose per branch, small commits that each pass the tests, commit bodies that say why, files staged by name, and a failing test before every bug fix. Use when starting a task, before committing, when a branch is growing a second purpose, or when fixing a bug."
---

# Change discipline

History is evidence. A reviewer, or you in six months, should be able to read the log and see
what changed, why, and that it worked at every step. These rules are for an agent or a person
making changes in any git repo. The repo's own written rules win where they differ.

## The rules

1. **Check the branch before touching a file.** `git branch --show-current`. On the default branch, stop and make or ask for a branch.
2. **One branch, one purpose, named for it.** If the task grows a second purpose, say so and give it its own branch. A refactor found on the way is a second purpose.
3. **Commits are small and each one passes the tests.** Any commit can be checked out and run. That is what makes bisecting and reverting possible.
4. **Preparation goes first, on its own.** Renames, moved code and new test data land in a commit that changes no behaviour. The behaviour change that follows is then short.
5. **Tests ship in the same commit as the behaviour.** Never "add tests" three commits later.
6. **A bug fix starts with a test that fails.** Write the test, watch it fail for the right reason, then fix. A test that never failed proves nothing.
7. **Stage files by name.** Never `git add -A` or `git add .`. Read `git status` and `git diff --staged` before every commit.
8. **The subject says the behaviour, the body says why.** See below.
9. **Never rewrite shared history or skip hooks.** No force-push, no amending or rebasing pushed commits, no `--no-verify`. If a hook fails, fix what it found.
10. **Never commit secrets or generated files.** `.env`, keys, build output, logs, caches, local data.
11. **Stay in scope.** Build what the task asks for. If it needs something from a later step, stop and say so.
12. **Read the whole diff before handing over.** If you cannot explain a line, it is not ready.

## Commit messages

Follow the repo's existing convention; read `git log --oneline -20` first. Without one:

```
<area>: <imperative summary of the behaviour, lower case, no full stop>

<What was wrong or missing. What the code does now. What is deliberately
left out, if a reader would expect it.>
```

- The subject describes behaviour, not files: `orders: reject a negative quantity`, not `update validators.py`.
- The body is prose in the order wrong, now, left out. Skip it only when the subject says everything.
- One purpose per commit. If the subject needs "and", it is two commits.

Good:

```
orders: reject a negative quantity

A negative quantity passed validation and produced a negative total,
which the payment step treated as a refund. Quantity must now be at
least 1. Zero is rejected too; there is no use for an empty line.
Existing orders are not re-validated.
```

## A typical sequence

For a new rule or guardrail, one commit each:

1. Test data or helpers the new tests need, with no behaviour change.
2. The rule and its tests.
3. Any stronger check on it, such as a mutation.
4. Documentation of what the rule does and what it leaves unchecked.

## Fixing a bug

1. Reproduce it and write down the symptom.
2. Write the smallest test that shows it. Run it and confirm it fails with the symptom, not with a typo.
3. Find the first place things went wrong and fix it there, not where the symptom showed.
4. Run the whole suite.
5. Commit test and fix together. The body gives symptom, cause and fix.

## Before handing over

- The repo's full check line passes, run by you, with the output read.
- `git status` shows nothing unexpected and nothing unstaged that belongs to the change.
- The diff against the base branch has one purpose and no leftovers: debug prints, commented-out code, unrelated formatting.
- New behaviour has a test. Docs are updated if the design changed.
- Push, pull request and merge are done only if the repo's rules or the user say you may.

## Review checklist

1. Does the branch have one purpose, and does its name say it?
2. Does each commit pass the tests on its own?
3. Does every behaviour change carry its tests in the same commit?
4. Does each bug fix have a test that fails without the fix? Revert the fix and try.
5. Do subjects describe behaviour and bodies explain why?
6. Is anything staged that should not be: secrets, generated files, unrelated edits?

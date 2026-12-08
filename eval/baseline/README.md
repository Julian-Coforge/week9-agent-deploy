# Baseline runs

The Claude API baseline that every other backend is compared with (PLAN.md §8, M0).

- `app_003_anthropic.json`: Sonnet 5.5 on the frozen test input, run on 2026-12-08.
  The national ID is stored masked, exactly as the CLI printed it.
- `tests/unit/eval/test_baseline.py` checks that the file names the frozen input's hash
  and that its cost agrees with the price table.

Do not write `eval/expected/` labels from this file. Labels come from the application
itself, so they do not inherit the model's mistakes.

Free text varies between runs. An earlier run of the same command gave the claim
description as "Kitchen fire; kitchen since fully rewired and refitted". The M7 scorer
must therefore compare structured fields exactly and must not exact-match free text.

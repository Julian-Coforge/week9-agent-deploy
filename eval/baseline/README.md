# Baseline runs

Recorded runs on the frozen test input (PLAN.md §8).

- `app_003_anthropic.json`: Sonnet 5.5 on the frozen test input, run on 2026-12-08 in M0.
  The national ID is stored masked, exactly as the CLI printed it. Kept as a record only:
  the Anthropic adapter was removed in M1b and this run is not compared in the eval.
- The GPT-6.2 Sol baseline that the other backends are compared with (M1b) is **not recorded
  yet**. It is one paid call: `uw run docs/test_input.json --step intake` with
  `OPENAI_API_KEY` in `.env`, saved here as `app_003_openai.json`.
- `app_003_ollama.json`: `llama3.2:3b` on Ollama, run natively on the Mac on 2026-12-09 in
  M3. $0. The personal fields are stored as `[REDACTED]`, exactly as the CLI printed them.
  The fields left visible (coverage, sum insured, claim year and amount) match the expected
  profile; the claim description is shorter ("Kitchen fire"). The 426 input tokens are about
  the prompt's 1,700 characters; the Sonnet baseline's 1,220 came from a different tokenizer
  and request format, so token counts are not comparable across backends.
- `tests/unit/eval/test_baseline.py` checks that the file names the frozen input's hash
  and that its cost agrees with the price table.

Do not write `eval/expected/` labels from this file. Labels come from the application
itself, so they do not inherit the model's mistakes.

Free text varies between runs. An earlier run of the same command gave the claim
description as "Kitchen fire; kitchen since fully rewired and refitted". The M7 scorer
must therefore compare structured fields exactly and must not exact-match free text.

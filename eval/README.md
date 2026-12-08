# eval (owner: Julian, M0 labels, M7 harness)

- `expected/`: hand-labelled `ApplicantProfile` per app, written in M0 **before** any backend is compared.
  Drafted on 2026-12-08 by Claude from the three application files only, without looking at any
  backend output, and checked by Julian against the applications before merge. Values follow the intake rules: national ID and coverage
  type come from the form, the national ID is stored masked (last four digits), dates are
  `YYYY-MM-DD`. Claim descriptions are a plain summary; the M7 scorer should not exact-match them.
  `tests/unit/eval/test_expected_profiles.py` checks each file is a valid `ApplicantProfile` with
  its application's ID and masked national ID.
- `results.csv` and the Markdown results table are written by the harness in M7. Niraj commits the Bedrock leg's results file.

Harness code lives in `src/underwriting/`; this folder holds data and results only. Eval runs call paid models, so their tests are marked `eval` and never run in CI.

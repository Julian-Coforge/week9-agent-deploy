# eval (owner: Julian, M0 labels, M7 harness)

- `expected/`: hand-labelled `ApplicantProfile` per app, written in M0 **before** any backend is compared.
- `results.csv` and the Markdown results table are written by the harness in M7. Niraj commits the Bedrock leg's results file.

Harness code lives in `src/underwriting/`; this folder holds data and results only. Eval runs call paid models, so their tests are marked `eval` and never run in CI.

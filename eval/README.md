# eval (owner: Julian, M0 labels, M7 harness)

- `expected/`: hand-labelled `ApplicantProfile` per app, written in M0 **before** any backend is compared.
  Drafted on 2026-12-08 by Claude from the three application files only, without looking at any
  backend output, and checked by Julian against the applications before merge. Values follow the intake rules: national ID and coverage
  type come from the form, the national ID is stored masked (last four digits), dates are
  `YYYY-MM-DD`. Claim descriptions are a plain summary; the M7 scorer does not exact-match them.
  `tests/unit/eval/test_expected_profiles.py` checks each file is a valid `ApplicantProfile` with
  its application's ID and masked national ID.
- `baseline/`: one recorded run per backend on the frozen test input. `uw eval` projects each
  backend's cost from its baseline token counts.
- `results.csv`: written by `uw eval` (M7, WEE-14), the Ollama and OpenAI legs run on Julian's Mac.
- `results_bedrock.csv`: the Bedrock leg (M6), run by Niraj on 2026-12-10 with the same harness
  functions and columns (below).
- `results.md`: one table for all three backends, written by
  `uw eval-merge eval/results.csv eval/results_bedrock.csv`.

Harness code lives in `src/underwriting/evaluation/`; this folder holds data and results only.
Eval runs call paid models, so they are run by hand and never in CI.

## How `uw eval` works

1. It loads the three applications from `data/applications/` and pairs each with the expected
   profile of the same file name.
2. It projects the worst-case cost: applications × repeats × 3 attempts × the backend's baseline
   cost per call. Over `--max-cost-usd` (default $1) it prints why, writes nothing and exits 2.
3. For each backend, application and repeat it calls `intake_agent` in-process. `uw run` prints
   personal fields as `[REDACTED]` (M2), so its stdout cannot be scored. A failed attempt is
   retried with the pipeline's retry policy (3 attempts, 0.5 s then 1 s backoff).
4. It scores the profile (below) and records attempts, latency (including any backoff), tokens
   and cost from the price table.
5. It writes `results.csv` (one line per run) and `results.md` (one line per backend and model)
   and prints the table.

`uw eval` overwrites `results.csv` and `results.md` with this machine's legs only. After a run,
`uw eval-merge eval/results.csv eval/results_bedrock.csv` rebuilds the combined `results.md`. The
merge refuses legs whose `input_sha256` differs for the same application, so every backend in
the table ran on byte-identical input, and it refuses a backend that appears in two legs.

## Scoring

Each check passes or fails. Accuracy is passed checks divided by all checks.

| Field | Rule |
|---|---|
| date of birth, coverage type, sum insured | exact match (`310000` equals `310000.0`) |
| full name, postcode | match after lower-casing and collapsing spaces |
| national ID | last four characters match: the expected files store it masked, and intake copies the full value from the form |
| each expected claim | year and amount, each an exact match, paired by position |
| claim description | **not scored**: free text that varies between runs |
| application ID | not scored: the agent sets it from the input, never from the model |

What must not appear adds a failed check: a field the expected profile does not have, a claim it
does not list, or a national ID copied into any other field. So inventing data always lowers the
score. APP-001 and APP-002 have 6 checks each, APP-003 has 8. A run that fails all its attempts
scores 0 on every check.

Worked example: if a model gets APP-003's date of birth wrong, it scores 7/8 = 0.875 and the CSV
says `wrong_fields=date_of_birth`. If it also invents a second claim, it scores 7/9 = 0.778.

`results.csv` holds field names, numbers, the input's SHA-256 and, for a failed run, the error
type only (such as `ProviderUnavailableError`), never the error message. It holds no names,
dates of birth, national IDs or postcodes, and tests check that.

## Results, 2026-12-10 (Julian's Mac, 3 repeats)

| Backend | Model | Runs | Escalated | Mean accuracy | Retries | p50 latency (ms) | p95 latency (ms) | Mean cost per run |
|---|---|---|---|---|---|---|---|---|
| ollama | llama3.2:3b | 9 | 0 | 1.000 | 0 | 2665 | 4601 | $0.000000 |
| openai | gpt-6.2-sol | 9 | 0 | 1.000 | 0 | 1912 | 2575 | $0.002152 |

- Both backends got every scored field right on every run, with no retries.
- Ollama ran natively on the Mac (not in the air-gap containers). Its p95 is the first run, which
  includes loading the model into memory; the other eight took 2.3 to 3.4 s.
- OpenAI is GPT-6.2 Sol through the Azure Foundry deployment (see `baseline/README.md`).
  Latency includes the network round trip. Total spend for the 9 runs: $0.019.
- A first attempt the same morning failed all 9 OpenAI runs in about 0.1 s each, because
  `OPENAI_BASE_URL` in `.env` was wrong. The harness then recorded no reason, so the `error`
  column was added before this run.
- Three synthetic applications cannot separate two models that both score 1.000. The result
  shows the 3B model is good enough on these inputs, not that it equals GPT-6.2 Sol in general.

## All three backends, 2026-12-10 (`results.md`)

| Backend | Model | Runs | Escalated | Mean accuracy | Retries | p50 latency (ms) | p95 latency (ms) | Mean cost per run |
|---|---|---|---|---|---|---|---|---|
| ollama | llama3.2:3b | 9 | 0 | 1.000 | 0 | 2665 | 4601 | $0.000000 |
| openai | gpt-6.2-sol | 9 | 0 | 1.000 | 0 | 1912 | 2575 | $0.002152 |
| bedrock | us.openai.gpt-6.2-sol | 9 | 0 | 1.000 | 0 | 1331 | 1759 | $0.002326 |

The Ollama and OpenAI legs ran on Julian's Mac, the Bedrock leg on Niraj's laptop, so latencies
come from different machines and networks.

## Bedrock leg, 2026-12-10 (Niraj's laptop, 3 repeats)

| Backend | Model | Runs | Escalated | Mean accuracy | Retries | p50 latency (ms) | p95 latency (ms) | Mean cost per run |
|---|---|---|---|---|---|---|---|---|
| bedrock | us.openai.gpt-6.2-sol | 9 | 0 | 1.000 | 0 | 1331 | 1759 | $0.002326 |

- Every scored field was right on every run, with no retries. Total spend for the 9 runs: $0.021.
- Called from the laptop under `cohort2-power` over the public Bedrock endpoint, not from the
  Fargate task, so the latency is not the VPC endpoint path's. The inputs are the same: the three
  `input_sha256` values equal those in `results.csv`.
- `uw eval` does not accept `bedrock` (`EVAL_BACKENDS`), and it overwrites `results.csv`. So
  the leg ran through a one-off driver that calls `load_eval_cases`, `run_eval` and `results_csv`
  with a `BackendPlan` of 548 input and 123 output tokens (the M6 Fargate run) and the default
  settings: 3 repeats, 3 attempts, $1 limit. The driver is in the pull request that added this
  file, not in the repo.
- Latency was measured on a different machine and network from the Ollama and OpenAI rows above,
  so compare it with care.


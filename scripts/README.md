# scripts

Helper scripts shared by both halves (for example image checks used by CI and `make`). Keep each one runnable locally and in CI, and keep secrets out of arguments.

- `mutation_check.py`: `make mutation` runs it. It breaks each rule in `mutations.toml` and fails if the fast tests still pass.
- `aws_run_task.sh <variant> <profile> [input-file]`: starts one intake task on Fargate, built from `terraform output -json run_task`. It prints the command before running it and has no default profile. It refuses an unknown variant, or one whose task definition or network path does not exist, before calling `aws`. Only the owner runs it, under `cohort2-admin`, on an explicit go-ahead (README.md, Release to AWS). `tests/unit/test_aws_run_task.py` runs it against stub `terraform` and `aws` commands.

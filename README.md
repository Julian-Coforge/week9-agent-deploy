# week9-agent-deploy

Week 9 lab: deploy one agent from the Week 8 multi-agent underwriting pipeline to AWS (ECR + ECS/Fargate) and to a simulated on-prem environment (Ollama), then document and compare both.

## Running tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest
```

Tests live in `tests/` (see `pytest.ini`).

## Docs

- [docs/PLAN.md](docs/PLAN.md): planning notes and rubric checklist
- [docs/test_input.json](docs/test_input.json): shared test input used for both deployments

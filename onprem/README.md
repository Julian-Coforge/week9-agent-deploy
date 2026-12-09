# onprem (owner: Julian, M3 and M4)

Simulated air-gapped deployment on a Mac with Docker (PLAN.md §2b).

Planned contents:

- `compose.yaml` or scripts that create `docker network create --internal uw-airgap` and run the `ollama` and `intake` containers on it only.
- `stage.sh`: on a connected machine, `docker save` the intake image and pre-load `llama3.2:3b` into a volume. Outputs go to `onprem/artefacts/` (gitignored).
- `load.sh`: load the tarball and model volume with no network.
- `airgap_probe.sh`: run inside the intake container. `curl https://api.openai.com`, `pip install` and public DNS must fail; `http://ollama:11434/api/tags` must succeed.

The `OllamaLLM` adapter itself lives in `src/underwriting/adapters/ollama_llm.py`, not here.

## Native run (M3)

Ollama on the Mac, no Docker, no network beyond `localhost`:

```bash
ollama serve                      # or start the Ollama Mac app
ollama pull llama3.2:3b           # once, about 2 GB
ollama list                       # screenshot 5
UW_LLM_BACKEND=ollama uw run docs/test_input.json --step intake
make test-slow                    # includes test_real_ollama_complete_returns_text
```

`OLLAMA_HOST` (default `http://localhost:11434`) and `UW_OLLAMA_MODEL` (default `llama3.2:3b`)
come from `.env`. Inside the air-gap network (M4) `OLLAMA_HOST` is `http://ollama:11434`.
The run costs $0: `llama3.2:3b` is priced at zero in `observability/pricing.py`, so the
cost line is still printed like the cloud backends'.

# onprem (owner: Julian, M3 and M4)

Simulated air-gapped deployment on a Mac with Docker (PLAN.md §2b).

Planned contents:

- `compose.yaml` or scripts that create `docker network create --internal uw-airgap` and run the `ollama` and `intake` containers on it only.
- `stage.sh`: on a connected machine, `docker save` the intake image and pre-load `llama3.2:3b` into a volume. Outputs go to `onprem/artefacts/` (gitignored).
- `load.sh`: load the tarball and model volume with no network.
- `airgap_probe.sh`: run inside the intake container. `curl https://api.anthropic.com`, `pip install` and public DNS must fail; `http://ollama:11434/api/tags` must succeed.

The `OllamaLLM` adapter itself lives in `src/underwriting/adapters/`, not here.

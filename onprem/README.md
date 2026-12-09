# onprem (owner: Julian, M3 and M4)

Simulated air-gapped deployment on a Mac with Docker (PLAN.md §2b).

## Air-gap proof (M4)

Two containers on a Docker network created with `--internal`: they can reach each other,
but nothing outside. `--network none` would also cut the agent off from Ollama, which is
why the network is internal rather than absent.

```
Mac (host) -- docker network create --internal uw-airgap
   |-- uw-ollama  (alias ollama; model in volume uw-ollama-models)   on uw-airgap only
   '-- intake     (image loaded from onprem/artefacts/intake.tar)    on uw-airgap only
         OLLAMA_HOST=http://ollama:11434
```

Run in this order. Only `airgap-stage` uses the internet.

```bash
make airgap-stage   # online: build the image, pull Ollama, docker save both to onprem/artefacts/,
                    # copy only llama3.2:3b (manifest + blobs) from ~/.ollama/models into the
                    # uw-ollama-models volume, about 2 GB
make airgap-up      # offline: remove both images, docker load them from the tarballs,
                    # create uw-airgap (--internal), start Ollama on it; prints `ollama list`
                    # and `Internal: true` (screenshot 5)
make airgap-run     # the probe, then intake on docs/test_input.json (screenshot 6)
make airgap-check   # the same proof as slow tests (tests/integration/test_airgap.py)
make airgap-down    # stop Ollama, remove the network; the volume and tarballs stay
```

`uw probe-airgap` runs inside the intake container and prints one line per check:

| Check | Expected | Why |
|---|---|---|
| HTTPS to `https://api.openai.com` | refused | no route to the internet; any HTTP answer, even 401, is a FAIL |
| `pip install --dry-run --ignore-installed requests` | refused | nothing can be installed after the image is loaded |
| `GET $OLLAMA_HOST/api/tags` | answers | the one service the agent needs is on the network |

It exits 0 only if all three pass. The intake run prints `input_sha256` first: the same
value as the AWS run, because both use the frozen `docs/test_input.json`.

Docker on a Mac has no GPU, so `llama3.2:3b` runs on the CPU and one intake run can take a
minute or more (`--request-timeout 300`). Give Docker Desktop at least 8 GB of memory.
`onprem/artefacts/` is gitignored.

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

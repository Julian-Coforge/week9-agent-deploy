---
name: "fde-engineering-patterns"
description: "Catalogue of reusable FDE patterns (integration, resilience, data pipelines, LLM systems, config, observability, security, testing, delivery). Use when designing, planning, building or reviewing any customer-facing project."
---

# FDE Engineering Patterns

A working catalogue of patterns that pay off across many Forward Deployed Engineering projects: integrating with messy customer systems, building data and AI pipelines, and shipping something that survives production and a handoff.

This skill works in tandem with `production-code-standards` (loose coupling, AAA tests, typed code) and `aaa-unit-testing`. Those govern how code is written; this one governs which structures to reach for. `production-code-standards` fixes the boundaries every project keeps (pure core, injected dependencies, one adapter per vendor, prompts in one place). This skill decides what goes beyond that, and its proportionality rule (step 2 below) also limits how finely the code is split into files.

## How to apply this skill

1. **Diagnose first.** Identify the actual forces: unreliable dependency, foreign data model, repeated runs, cost pressure, untrusted input, multiple tenants, handoff to another team. Use the Selection Guide at the bottom.
2. **Pick the smallest set that addresses those forces.** Patterns have a cost. Do not add a circuit breaker to a script that runs once a day. Name what you are deliberately leaving out and why.
   - The same applies to structure. A pattern is a boundary, not a file count: ports and adapters needs one ports module and one adapter per external system, not a package per layer. Follow "Proportionate structure" in `production-code-standards`: group small adapters together, keep one concern in one module, and avoid modules under about 40 lines that are not a boundary.
3. **Name the pattern in code and docs.** Class names, module names and ADRs should use the pattern name (`CrmAntiCorruptionLayer`, `OutboxRelay`) so the next engineer recognises it.
4. **When reviewing, check for the missing pattern, not just bugs.** Typical gaps: no timeouts, non-idempotent writes, customer schema leaking into domain code, prompts with no evals, no correlation ID.
5. **Explain the trade-off** in one or two sentences whenever a pattern is recommended.

---

## 1. Integration and boundaries

**Adapter**
- Use: wrap a third-party API or SDK so it matches an interface you own.
- Rule: one adapter per external system; the rest of the code depends on the interface, never the SDK.

**Anti-corruption layer (ACL)**
- Use: the customer's data model is messy, inconsistent or different from your domain.
- How: a translation layer at the edge maps their records to your domain models and back. Their field names, nulls-as-strings, and status codes never pass this layer.
- Pitfall: letting "just one" customer field leak into core logic. That is how a codebase becomes customer-specific.

**Facade**
- Use: a complex subsystem (several APIs, auth, pagination) should look like a few simple calls to the rest of the app.

**Ports and adapters (hexagonal architecture)**
- Use: default structure for any non-trivial service.
- How: core domain logic depends only on interfaces (ports: `CustomerSource`, `LlmClient`, `Notifier`). Infrastructure provides adapters. Wire them together in one composition root.
- Benefit: swapping Postgres for Snowflake or OpenAI for Anthropic is a new adapter, not a rewrite; tests use fakes.

**Repository**
- Use: hide data access behind a collection-like interface (`get`, `add`, `find_by_email`).
- Pitfall: leaking ORM objects or SQL fragments out of the repository.

**Unit of work**
- Use: several repository changes must commit or roll back together.

**Gateway / typed API client**
- Use: every outbound HTTP integration. One class owns base URL, auth, retries, timeouts, pagination and error mapping, returning typed results.

**Strategy**
- Use: the algorithm varies by customer, config or input (matching rules, chunking strategy, pricing logic).

**Registry / plugin factory**
- Use: choose an implementation by name from config (`"salesforce" -> SalesforceSource`). New integrations register themselves; no growing if/elif chains.

**Dependency injection**
- Use: always. Pass collaborators in via constructors; no hidden globals or module-level clients. Makes testing with fakes trivial.

**Strangler fig**
- Use: replacing a legacy system. Route traffic through a facade, migrate one capability at a time, delete the old path when traffic reaches zero.

**Parse, don't validate (boundary validation)**
- Use: all data entering from outside: API payloads, files, customer DB rows, LLM output.
- How: parse into a typed model (Pydantic) at the boundary. Inside the system, assume types are correct. Fail loudly at the edge with a useful error.

**DTOs separate from domain models**
- Use: the wire format (API schema, CSV columns) should not be your domain object. Map between them explicitly.

**API versioning and backward compatibility**
- Use: anything other teams or customers call. Add fields, never repurpose or remove them without a version bump.

---

## 2. Resilience

**Timeouts everywhere**
- Every network call has a connect and read timeout. No exceptions. A missing timeout is a production incident waiting to happen.

**Retry with exponential backoff and jitter**
- Use: transient failures (429, 503, connection reset).
- Rules: retry only idempotent operations or ones protected by an idempotency key; cap attempts and total time; honour `Retry-After`; never retry 4xx validation errors.

```python
from tenacity import retry, stop_after_attempt, wait_random_exponential, retry_if_exception_type

@retry(
    retry=retry_if_exception_type(TransientError),
    wait=wait_random_exponential(multiplier=0.5, max=20),
    stop=stop_after_attempt(5),
    reraise=True,
)
def fetch_page(client: CrmClient, cursor: str | None) -> Page:
    return client.list_contacts(cursor=cursor, timeout=10)
```

**Circuit breaker**
- Use: a dependency is failing repeatedly. After N failures, open the circuit and fail fast (or fall back) for a cool-down period, then allow a trial request (half-open).
- Benefit: stops retry storms and thread exhaustion.

**Fallback chain**
- Use: there is an acceptable alternative: secondary model or provider, cached result, simpler heuristic, default value.
- Rule: log every fallback with the reason so silent degradation is visible.

**Graceful degradation**
- Decide in advance what a reduced but still useful response looks like (e.g. search without reranking, answer without personalisation).

**Bulkhead / concurrency limits**
- Use: isolate resources per dependency or tenant (separate pools, semaphores) so one slow integration cannot starve everything else.

**Client-side rate limiting (token bucket)**
- Use: you call an API with quotas. Throttle yourself rather than relying on 429s.

**Idempotency keys**
- Use: any operation that may be retried or delivered twice: payments, record creation, webhook handling, job runs.
- How: the caller supplies a stable key; the server stores key -> result and returns the stored result on repeats.

**Dead-letter queue (DLQ)**
- Use: a record or message fails after retries. Park it with error context for inspection and replay; do not block the pipeline or drop it silently.

**Poison message handling**
- Count delivery attempts; after the limit, move the message to the DLQ.

**Health checks (liveness vs readiness)**
- Liveness: the process is alive. Readiness: dependencies are reachable and it can serve traffic.

**Hedged requests** (advanced)
- Use: tail latency matters. Send a second request if the first has not returned by p95; take whichever wins. Only for idempotent reads.

---

## 3. Data and pipelines

**Idempotent upsert / merge**
- Use: every sync and load. Re-running the job must produce the same end state.

```sql
INSERT INTO customers (external_id, email, name, updated_at)
VALUES (:external_id, :email, :name, :updated_at)
ON CONFLICT (external_id) DO UPDATE
SET email = EXCLUDED.email,
    name = EXCLUDED.name,
    updated_at = EXCLUDED.updated_at
WHERE customers.updated_at < EXCLUDED.updated_at;
```

**Incremental load with watermark / cursor**
- Use: large sources. Track the high-water mark (`updated_at`, sequence ID, API cursor) and fetch only newer records.
- Pitfalls: clock skew and equal timestamps. Use `>=` with dedupe, or a small overlap window.

**Change data capture (CDC)**
- Use: you need near-real-time changes from a database. Read the transaction log (Debezium, native CDC) rather than polling.

**Transactional outbox**
- Use: you must update the DB and publish an event, and they must not drift.
- How: write the business change and an `outbox` row in one transaction; a relay publishes outbox rows and marks them sent.

**Saga / compensating actions**
- Use: a multi-step process spans systems with no shared transaction. Each step has an undo action that runs if a later step fails.

**Checkpointing**
- Use: long batch jobs. Persist progress so a crash resumes instead of restarting.

**Backfill and replay**
- Design pipelines so any time range can be reprocessed from raw data. Keep raw inputs immutable (bronze / silver / gold, or raw / staged / curated).

**Deduplication**
- Define a natural or composite key early. At-least-once delivery means duplicates will happen.

**Reconciliation**
- Periodically compare source and target counts and checksums; alert on drift. Customers trust syncs that prove themselves.

**Data quality checks / data contracts**
- Assert expectations (non-null keys, value ranges, row-count deltas) at pipeline stage boundaries. Fail or quarantine on breach.

**Schema evolution**
- Additive changes only by default. Tolerate unknown fields on read. Version schemas explicitly.

**Slowly changing dimensions (SCD type 2)**
- Use: history matters. Keep `valid_from` / `valid_to` rows instead of overwriting.

**Expand / contract migrations**
- Change schemas in backward-compatible steps: add the new column, dual-write, backfill, switch reads, then remove the old column.

---

## 4. Async and messaging

**Queue-based load levelling**
- Use: spiky input, slow processing. Put a queue between producer and worker.

**Competing consumers**
- Scale throughput by adding workers on one queue. Requires idempotent handlers.

**Publish / subscribe**
- Use: several independent reactions to one event. Producers do not know consumers.

**At-least-once delivery + idempotent consumers**
- Assume every message may arrive twice. Exactly-once is rarely real; idempotency is.

**Webhook receiver pattern**
- Verify the signature, persist the raw payload, return 2xx fast, process asynchronously, dedupe by event ID.

**Background job with status polling**
- Use: long operations behind an API. Return a job ID immediately; expose `GET /jobs/{id}`.

---

## 5. LLM and AI systems

**Provider abstraction (adapter)**
- One `LlmClient` interface; adapters per provider. Normalise messages, tool calls, usage and errors.

**Model fallback**
- Ordered list of models/providers; fall back on timeout, rate limit or outage. Log each fallback.

**Model routing / cascade**
- Use: cost or latency pressure. Send simple requests to a small, cheap model; escalate on low confidence, validation failure or complexity signals.

**Structured output with validate-and-repair loop**
- Use: any time code consumes model output.

```python
def extract(llm: LlmClient, text: str, max_repairs: int = 1) -> Invoice:
    raw = llm.complete(prompt=render("extract_invoice", text=text), response_format=Invoice)
    for attempt in range(max_repairs + 1):
        try:
            return Invoice.model_validate_json(raw)
        except ValidationError as err:
            if attempt == max_repairs:
                raise ExtractionFailed(str(err)) from err
            raw = llm.complete(prompt=render("repair_json", output=raw, error=str(err)))
    raise AssertionError("unreachable")
```

**Prompts as versioned artifacts**
- Store prompts as templates in files or a registry, version them, reference by name and version. Log the prompt version with every call.

**Eval harness with golden dataset**
- A fixed set of representative inputs with expected outputs or rubrics. Run on every prompt, model or retrieval change, ideally in CI. No prompt change ships without an eval run.

**LLM-as-judge (with care)**
- Use for subjective quality at scale. Calibrate against human labels; use rubrics; check judge agreement.

**RAG with grounding and citations**
- Retrieve, then answer only from retrieved context, citing chunk IDs. Return "not found" when context is insufficient.

**Hybrid retrieval + reranking**
- Combine keyword (BM25) and vector search; rerank the top-k with a cross-encoder. Usually beats either alone.

**Chunking strategy as a Strategy**
- Chunk by document structure (headings, sections) with overlap; make chunker pluggable and evaluate choices.

**Input and output guardrails**
- Input: topic filters, PII detection, size limits. Output: schema validation, policy checks, groundedness checks.

**Prompt-injection defence**
- Treat retrieved documents, emails, web pages and tool output as data, never instructions. Delimit them clearly. Never grant tools more power than the least-trusted input deserves.

**PII redaction / tokenisation**
- Strip or tokenise sensitive fields before sending to external models when policy requires; rehydrate after.

**Tool allowlisting and least privilege**
- Agents get only the tools and scopes they need. Read-only by default. Destructive tools require confirmation.

**Human-in-the-loop checkpoints**
- A person approves irreversible or high-impact actions (sending messages, writing to customer systems, payments).

**Bounded agent loop**
- Max steps, max tokens, max wall-clock time, and a clear termination condition. Log every step.

**Caching (exact and semantic)**
- Exact-match cache keyed on (model, prompt version, inputs). Semantic cache for near-duplicate queries, with a similarity threshold and TTL. Use provider prompt caching for long, stable prefixes.

**Context / token budget management**
- Count tokens before calling. Prioritise, summarise or truncate history deliberately; never let the provider truncate silently.

**Streaming responses**
- Stream to users for perceived latency; still validate the full output before acting on it.

**Cost and usage tracking per request**
- Record model, input/output tokens, cost, latency, tenant and feature on every call. Budget alerts per tenant.

**Determinism controls**
- Low temperature for extraction and classification; pin model versions; record seeds where supported.

---

## 6. Configuration and deployment

**Twelve-factor config**
- Config in environment or config files, not code. Same artifact runs in dev, staging and prod.

**Typed settings object**
- Load and validate config once at startup (Pydantic `BaseSettings`); fail fast on missing values.

**Per-tenant configuration**
- Customer-specific behaviour (field mappings, thresholds, enabled features) lives in config, so one codebase serves every deployment.

**Feature flags**
- Ship dark, enable per tenant, roll back without deploys. Remove stale flags.

**Secrets management**
- Secrets come from a vault or secret manager, never from code or committed files. Rotate them.

**Infrastructure as code**
- Terraform, Pulumi, Bicep or CDK. Customer environments must be reproducible.

**Containerisation**
- One image per service, pinned dependencies, non-root user, health checks.

**Blue/green and canary releases**
- Shift traffic gradually; watch metrics; automatic rollback on regressions.

**Shadow mode**
- Run the new version on real traffic in parallel, compare outputs, do not serve them. Ideal for model or prompt swaps and system migrations.

---

## 7. Observability

**Structured logging**
- JSON logs with consistent keys (`event`, `tenant_id`, `correlation_id`, `duration_ms`). No print statements. Never log secrets or raw PII.

**Correlation IDs**
- Generate or accept one ID per request; propagate it through every service, queue message and LLM call.

**Distributed tracing**
- OpenTelemetry spans around external calls, DB queries and LLM calls (include model, tokens, prompt version as attributes).

**Metrics: RED and USE**
- Services: Rate, Errors, Duration. Resources: Utilisation, Saturation, Errors. Plus business metrics (records synced, answers grounded).

**SLOs and alerting**
- Alert on user-facing symptoms against SLOs, not on every error.

**Audit log**
- Append-only record of who or what changed which data, when, and why. Essential for agents acting on customer systems.

---

## 8. Security

- **Least privilege** for service accounts, DB users, API scopes and agent tools.
- **Parameterised queries only.** Never build SQL with string formatting.
- **Authenticate and authorise at the boundary**; check tenant ownership on every data access (multi-tenant isolation).
- **Encrypt** in transit (TLS) and at rest.
- **Data minimisation:** fetch, store and send only the fields you need; set retention periods.
- **Dependency hygiene:** pinned versions, vulnerability scanning, lockfiles.
- **Validate and size-limit uploads**; never execute customer-provided content.

---

## 9. Testing

- **Test pyramid:** many fast unit tests, fewer integration tests, a handful of end-to-end tests.
- **Fakes over mocks:** in-memory implementations of your ports (`FakeCrm`, `FakeLlmClient`). Ports and adapters make this natural.
- **Contract tests** for each adapter against the real API's documented behaviour, or consumer-driven contracts (Pact).
- **Recorded fixtures (VCR-style)** for external APIs, refreshed periodically.
- **Integration tests with real dependencies** in containers (Testcontainers for Postgres, Redis, queues).
- **Property-based tests** (Hypothesis) for parsers, mappers and idempotency ("running twice equals running once").
- **Golden / snapshot tests** for transformations and rendered prompts.
- **Evals** (section 5) are the test suite for LLM behaviour; keep them separate from unit tests and mark them slow.

---

## 10. FDE delivery practices

- **Walking skeleton:** a crude end-to-end flow on real customer data in week one; deepen afterwards.
- **Thin vertical slices:** deliver one complete use case at a time rather than one layer at a time.
- **Get real data early:** a sample of the customer's actual data reveals more than any spec.
- **Spike, then rebuild:** time-box exploratory code, then rewrite it properly; do not ship the spike.
- **Architecture decision records (ADRs):** one short file per significant decision: context, decision, consequences.
- **Build for the handoff:** README, runbook (how to deploy, rotate secrets, replay the DLQ, roll back), architecture diagram, and config reference. Assume someone else operates this next month.
- **Demo-driven milestones:** every milestone ends in something the customer can see working.
- **Make cost visible:** estimate and track infra and model costs from day one.

---

## Selection guide

| Problem or force | Reach for |
|---|---|
| Customer API or schema is messy or will change | Anti-corruption layer, adapter, DTO mapping, boundary validation |
| Need to swap vendors or models later | Ports and adapters, registry, dependency injection |
| Dependency is flaky or rate-limited | Timeouts, retry with backoff and jitter, circuit breaker, client-side rate limiting, fallback |
| Job or request may run twice | Idempotency keys, upsert/merge, dedupe, idempotent consumers |
| DB write plus event must stay consistent | Transactional outbox |
| Multi-step process across systems | Saga with compensating actions, checkpointing |
| Large or frequently changing source data | Incremental load with watermark, CDC, reconciliation |
| Bad records keep breaking the pipeline | Boundary validation, data quality checks, DLQ |
| Spiky load or slow processing | Queue-based load levelling, competing consumers, bulkheads |
| Code consumes LLM output | Structured output with validate-and-repair, guardrails |
| LLM cost or latency too high | Routing/cascade, caching, token budgets, prompt caching |
| Unsure whether a prompt or model change is better | Eval harness, shadow mode, LLM-as-judge (calibrated) |
| Answers must be trustworthy | RAG with citations, hybrid retrieval and reranking, groundedness checks |
| Agent acts on real systems | Tool allowlist, least privilege, human-in-the-loop, bounded loop, audit log |
| Untrusted text reaches the model | Prompt-injection defence, PII redaction |
| Many customers on one codebase | Per-tenant config, feature flags, tenant isolation checks |
| Replacing a legacy system | Strangler fig, shadow mode, expand/contract migrations |
| Hard to debug in the customer's environment | Structured logging, correlation IDs, tracing |
| Another team will run this | Build-for-handoff docs, ADRs, IaC, runbooks |

## Anti-patterns to flag in reviews

- Network call with no timeout.
- Retrying non-idempotent writes.
- Plain `INSERT` in a sync job that can be re-run.
- Customer field names or status codes inside domain logic.
- SDK clients created at module level or deep inside business functions.
- `json.loads` on LLM output with no schema validation.
- Prompts as inline f-strings scattered through the code, with no version or evals.
- Agents with write access and no confirmation step.
- Silent fallbacks or swallowed exceptions with no log.
- Secrets in code, notebooks or committed `.env` files.
- Logs containing raw PII or full prompts with customer data, without policy approval.
- A pattern added "just in case" with no force that justifies it.
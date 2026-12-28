# CALDERA — Cascading Alert & Log Diagnostics Engine for Root-Cause Analysis

**Autonomous Production Incident & On-Call Triage Engine**

[Interactive demo](https://guna2007.github.io/CALDERA/) · [Architecture](#evidence-flow) · [Benchmarks](reports/) · [Audit](reports/audit.md) · [Walkthrough](docs/walkthrough.md)

When orders and payments time out together, which service failed first? CALDERA correlates alerts, looks for independent corroboration and shows an on-call engineer which observations support a cause. The included cascade points to the auth service's saturated database connection pool. Repeating a timeout alone leaves the investigation inconclusive.

The public site is a six-case **recorded simulation**. The backend runs privately. All examples use synthetic telemetry. There is no remediation tool.

## Engineering highlights

- Engineered three event-driven microservices with a transactional outbox, idempotency keys and RabbitMQ dead-letter queues. Sustained **1,200 synthetic webhooks/min** at **7.89 ms p95** ingestion latency in Linux CI and reconciled all **18,000** accepted alerts.
- Grouped **10,000 synthetic stack traces** into five recurring templates, reducing estimated inference cost by **99.65%** versus raw input at reference token rates. Measured **5.41 ms p95** for 1,000 validated Redis and pgvector lookups after embedding.
- Built a read-only triage agent with hybrid RAG, BM25, dense retrieval, cross-encoder reranking and reviewer-verified feedback. Retrieved the expected runbook in the top three for **27/27 diagnosable cases** in a 30-incident synthetic evaluation.

The [Linux CI measurements](reports/README.md) cover webhook acceptance and warm retrieval. The [local audit](reports/audit.md) measured 27.92 ms steady ingestion p95 on Windows. The cost comparison uses a duplicate-heavy synthetic workload, a single local model and reference token rates. It excludes model routing and billed savings.

![Recorded overview with four diagnosed, one inconclusive and one degraded case](docs/screenshots/overview-1440.png)

[Independent engineering audit](reports/audit.md) · [Résumé source](docs/resume.tex)

## What the project taught me

| Engineering question | Design and tools | What the tests showed |
| --- | --- | --- |
| What happens when the broker stops? | Python 3.11, FastAPI, Pydantic, SQLAlchemy, asyncpg, PostgreSQL, Alembic, RabbitMQ and aio-pika | Writing the alert and outbox together kept ingress available. Killing the worker showed why a lease, a unique result and a late acknowledgement all matter. |
| Which service failed first? | Event-time correlation, trace IDs, direct dependencies, template normalization and MiniLM embeddings | In the cascade, auth exhausted its database pool before orders and payments timed out. A simultaneous unrelated fault stayed separate. |
| Can a runbook prove the cause? | BM25, pgvector cosine search, reciprocal rank fusion, Sentence Transformers and a MiniLM cross-encoder | Both retrieval modes found the relevant runbook in all 27 diagnosable cases. The model still needed current logs, independent metrics and a consistent timeline. |
| When is it safe to reuse a review? | Redis, versioned PostgreSQL knowledge, deployment checks and evidence validation | A prior resolution matched 1,000 prepared requests and was rejected for 100 deployment mismatches. Only explicit verification adds retrieval data. |
| How should a model failure appear? | Ollama, Qwen 2.5, schema validation, bounded generation and circuit breakers | A provider failure produced a degraded result. Counting it as a correct abstention would inflate the evaluation. |
| What can a visitor verify? | React, TypeScript, Vite, Zod, Playwright, OpenTelemetry spans, structured logs and Prometheus metrics | The public replay worked without backend requests at 390 and 1440 px. In the private stack, trace context follows an alert from ingress to consumption. |
| How do releases recover? | Docker Compose, Caddy, GitHub Actions, uv, npm, Ruff, pytest and actionlint | A local rehearsal verified readable backups and rollback with an unchanged schema. A schema change requires operator recovery. |

### Retrieval and diagnosis

[Retrieval implementation](src/caldera/worker/knowledge.py) · [Evidence gate](src/caldera/worker/signals.py) · [Evaluation](src/caldera/feedback/evaluation.py) · [Model setup](docs/models.md) · [Deployment](docs/deployment.md)

With semantic assets installed, the worker filters active passages by environment and service, retrieves up to ten lexical and ten dense candidates, fuses their ranks, then reranks up to ten passages and returns three. Without those assets it labels the reduced BM25 path. The live stack uses pgvector. The isolated evaluator scores dense vectors in memory.

| Qwen 2.5 0.5B configuration | Runbook Recall@3 | Correct root causes | Correct abstentions | Degraded |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 27/27 | 13/27 | 0/3 | 17/30 |
| Hybrid retrieval and reranking | 27/27 | 18/27 | 0/3 | 12/30 |

The same five active runbooks cover the five supported fault families. That makes retrieval relatively easy. The hybrid run returned five additional correct diagnoses, but these two runs cannot isolate the effect of reranking. All three ambiguous cases degraded in both runs. The deterministic simulation abstained on all three in a separate policy test.

## Historical Linux CI measurements

| Synthetic experiment | Result |
| --- | --- |
| Offline webhook acceptance | 12,000 steady and 6,000 burst requests, zero observed loss, 7.89 ms steady p95 |
| Stack replay | 10,000 records assigned to five completed incidents |
| Verified semantic reuse | 5.41 ms p95 after embedding, 1,000 matches and zero false hits on 100 deployment mismatches |
| Real Qwen 2.5 0.5B with lexical retrieval | 13/27 correct causes and 0/3 correct abstentions, below both targets |

[Measurement details](reports/README.md) separate CPU model results from deterministic simulations. These runs used isolated GitHub-hosted Linux runners. They establish no production or customer performance.

## Run from a clean clone

Use Python 3.11, uv 0.13.13, Docker with Compose v2.40.3 or compatible and Node 22.14.0. Start Docker first. A network connection is needed for the first install. No model, API key or cloud account is required.

```sh
git clone https://github.com/guna2007/CALDERA.git
cd CALDERA
uv sync --locked
uv run caldera setup
docker compose up --build -d --wait --wait-timeout 180
uv run caldera demo
```

The CLI prints a completed incident with three services and the simulated cause `auth: connection pool exhaustion`. Setup fills missing local values in ignored `.env`. Keep the generated database and broker passwords unchanged for existing volumes. See [Docker-only setup](docs/deployment.md) for the version without host Python.

```sh
cd dashboard
npm ci
npm run dev
```

Open http://127.0.0.1:5173. Copy READ_TOKEN directly from your local .env into **Read token**. Optionally enter REVIEW_TOKEN to start scenarios or submit a review. Refresh clears both. Keep INGEST_TOKEN for webhooks. Never paste tokens in chat, URLs, screenshots or a public build.

| Component | Interface | Responsibility |
| --- | --- | --- |
| Gateway | 127.0.0.1:8000 | Validate alerts, scrub sensitive fields, commit alerts and outbox together, serve queries and coordinate demos |
| Worker | Private AMQP consumer | Assign memberships, own jobs, evidence and revisions, recover leases |
| Feedback | 127.0.0.1:8001 | Record reviews, resolve incidents and index verified knowledge transactionally |
| Dashboard | 127.0.0.1:5173 or static files | Live proxy or bundled read-only replay |
| Infrastructure | Compose network only | PostgreSQL with pgvector holds durable state, RabbitMQ carries IDs and Redis accelerates lookups and limiting |

## Evidence flow

```mermaid
flowchart TD
  A[Scoped webhook] --> G[Gateway]
  G -->|one transaction| P[(Alert and outbox)]
  P --> R[Relay with publisher confirms]
  R --> Q[Durable RabbitMQ queues]
  Q --> W[Worker and expiring lease]
  W --> C[Event-time correlation and template grouping]
  C --> T[Read-only evidence and ranked passages]
  K[(Verified knowledge)] --> T
  T --> B{Supported by current evidence?}
  B -->|yes| D[Validated diagnosis]
  B -->|no| U[Inconclusive or degraded]
  D --> H[(Revision history)]
  U --> H
  H --> F[Engineer review]
  F -->|explicit verification| K
```

An HTTP 202 means PostgreSQL committed the alert. Broker availability does not decide acceptance. A confirmed message can still be delivered twice after a crash. Unique memberships, job IDs, lease ownership and a single result per job protect the stored outcome. Generation itself may repeat after a crash. The worker retries transient failures with jitter and sends exhausted jobs to the failure queue. Replay reads the authoritative job record and appends an audit entry. DLQ messages remain available for inspection.

Within a five-minute event window, a shared trace, compatible direct edge or repeated same-service template can join an incident. An environment lock keeps assignment simple at the cost of serialized writes per environment. The initial snapshot waits five seconds. A new service, deployment or template can open a revision. Older results stay visible. A resolved incident stays closed.

| Evidence | Points |
| --- | ---: |
| Direct supported fault signal | 40 |
| Independent metric confirming that fault | 25 |
| Consistent event ordering | 20 |
| Dependency path or demonstrated local origin | 15 |

The score is a heuristic. A diagnosis also needs both direct and independent signals, valid references, at least 75 points and no major conflict. The provider can propose only a supported cause. Missing evidence yields an inconclusive result, provider exhaustion yields a degraded result and exhausted processing retries yield a failed job. Knowledge reuse still passes the gate. A helpful rating alone changes no knowledge.

## API and operations

Send a bearer token for the indicated scope. The canonical payload below shows a single observation. Without a separate metric it should remain inconclusive.

```json
{"source":"synthetic","external_id":"event-1","occurred_at":"2026-12-28T01:00:00Z","environment":"lab","service":"orders","severity":"critical","trace_id":"trace-1","deployment_id":"release-42","message":"Connection pool exhausted SQLSTATE 53300"}
```

| Request | Scope | Response |
| --- | --- | --- |
| POST /v1/alerts | ingest | 202 with alert_id and status_url, 409 on conflicting external ID |
| GET /v1/alerts/{id} | read | Scrubbed event and assigned incident_id |
| GET /v1/incidents?limit=20&offset=0 | read | Page of incidents and total |
| GET /v1/incidents/{id} | read | Latest investigation and earlier revisions |
| POST /v1/demo-runs | review | Send scenario_id and poll the returned run_id |
| GET /v1/demo-runs/{id} | read | running, completed or failed |
| POST /v1/incidents/{id}/feedback on port 8001 | review | Send revision, rating, verified, corrected_cause, resolution, evidence_ids and optional resolve or supersede incident ID. Stale revisions return 409. |

Alerts are limited to 256 KiB. Invalid payloads return 422, oversized alerts 413, rate excess 429 and database outages 503. The per-source bucket allows 100 requests/s and a burst of 200. Redis loss uses a smaller in-process bucket. Both HTTP services expose /health/live, /health/ready and /metrics. Readiness reports worker heartbeat and relay backlog separately. Use only synthetic inputs. Pattern-based scrubbing can miss unfamiliar secrets, names or encoded data. Source labels and telemetry are trusted only within this synthetic environment. The shared review credential identifies one local reviewer.

## Commands from the repository root

```sh
uv run caldera demo --scenario ambiguous
uv run caldera eval
uv run caldera export-replay > replay.tmp.json
# After a successful export, replace dashboard/src/replays.json with replay.tmp.json.
uv run caldera replay --job-id FAILED_JOB_ID --actor LOCAL_OPERATOR
docker compose ps
docker compose logs --tail 60 gateway worker feedback
docker compose down
```

Demo choices are pool, cascade, deploy, ambiguous, cache and outage. Only one runs at a time. Every run has a new environment. The cache case first verifies a separate synthetic resolution. Export requires a running offline Compose stack. It starts six new isolated demo runs through the gateway, checks their stored revisions and verified seed, and emits only the replay schema. Allow about a minute. Avoid redirecting over a working recording until the command succeeds. Redirect using a UTF-8 shell such as PowerShell 7.4+. See [benchmarks](reports/README.md) before running `uv run caldera load`. Use a new Compose project to reset a test environment without deleting volumes.

| Mode | Generation | Retrieval |
| --- | --- | --- |
| Default | Deterministic simulation | Templates, BM25 and exact verified signature reuse |
| Optional local | Ollama on CPU | Optional MiniLM, pgvector, rank fusion and cross-encoder |
| Hosted | Disabled by default | Requires explicit endpoint, rate acknowledgement, credential and positive reserved budget |

The [model guide](docs/models.md) covers licenses, revisions, installation, token trials and rate assumptions. Inference has a two-call ceiling. Current fault families and read-only tools operate on bounded synthetic signals. They do not inspect a real production cluster or establish causality outside the supported taxonomy.

## Verify and troubleshoot

```sh
uv run ruff check .
uv run pytest
python deploy/check.py
python -m unittest discover -s deploy
cd dashboard
npm ci
npm run typecheck
npm test
npm run build:live
npm run build:replay
npm run verify
npx playwright install chromium
npm run browser
```

The default dashboard build produces dist/replay. The live build produces dist/live. With isolated Compose services running, set CALDERA_INTEGRATION=1 before running pytest from the root. In dashboard, run `node tests/connected.mjs` with port 5173 free. The separate browser suite tests a stopped backend and intercepted permission errors. The recovery drill stops processes in its disposable project. For a local rehearsal use a fresh project named caldera-audit followed by digits. Set both COMPOSE_PROJECT_NAME and CALDERA_DISPOSABLE_PROJECT to that exact name before starting it and running `uv run python scripts/failures.py`.

If Docker cannot connect, check `docker info` and start the Linux engine. For a 401, check token scope. For a 409, reload the latest revision. For a persistent collecting state inspect worker health, RabbitMQ and outbox backlog. If semantic assets are missing, the investigation lists its lexical fallback. Use the [delivery runbook](docs/deployment.md) for release, backup and rollback. No VM or hosted inference account is required.

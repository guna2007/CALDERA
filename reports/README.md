# Measurement record

[Full engineering audit](audit.md) · [Three-arm token comparison](audit.md#three-arm-token-benchmark) · [Local benchmark data](audit.json) · [Architecture](../README.md#evidence-flow)

All data are synthetic. Each link identifies a distinct measurement boundary. Hosted model billing was disabled.

## Gateway latency and durability

[Measured JSON](ingress.json) · [Isolated public runner](https://github.com/guna2007/CALDERA/actions/runs/52267108178) · [Driver](../src/caldera/feedback/load.py)

| Phase | Offered rate | Accepted | Client p95 | Drain |
| --- | ---: | ---: | ---: | ---: |
| Warm-up, 60 s | 20/s | 1,200 | 7.48 ms | 1.04 s |
| Steady, 600 s | 20/s | 12,000 | 7.89 ms | 1.08 s |
| Burst, 60 s | 100/s | 6,000 | 8.24 ms | 7.54 s |

The four-core Linux runner returned HTTP 202 for every request. After warm-up, 18,000 unique accepted IDs reconciled to stored alerts in completed incidents. Zero errors, throttles, missing records, DLQ jobs or unfinished assignments were observed. The steady measurement met the 1,200/min and 18 ms objectives. This loopback, offline test groups alerts. It does not measure generation throughput or WAN latency.

## Durable stack replay

[Measured JSON](stacks.json) · [Isolated replay](https://github.com/guna2007/CALDERA/actions/runs/52268722126)

A separate container run submitted the 10,000 seeded traces through the gateway persistence function, bypassing HTTP for this experiment. The broker and workers assigned all 10,000 records to five completed incidents in 93.81 seconds including writes and drain. Five templates yielded five clusters with no false or missed pairs on this deliberately simple workload. From a clean offline stack run `docker compose exec -T gateway python - < scripts/stack_replay.py` in a POSIX shell. The same check exercised ambiguous, outage, verified reuse and deployment scenarios. [Recovery CI](https://github.com/guna2007/CALDERA/actions/runs/52268320460) also exercised delayed retries, a permanent error, confirmed failure-queue publication and audited replay with the original job ID.

## Ollama generation

[First run](ollama-initial.json) · [Constrained rerun](ollama.json) · [Runner](https://github.com/guna2007/CALDERA/actions/runs/52268571523)

Qwen 2.5 0.5B ran on CPU with BM25 and no embedding assets. The first attempt degraded on all 30 held-out cases. The revised JSON schema restricts generated service and family combinations to the input services and public taxonomy, and restricts citation choices to observed IDs. It never supplies a gold answer. Both runs used the same gate, fixture set and generation limits. Because this rerun followed an observed failure, treat it as a regression result on a reused test set.

| Held-out metric | Observed | Target |
| --- | ---: | ---: |
| Correct initiating service and fault | 13/27 (48.1%) | 24/27 |
| Correct abstentions | 0/3 | 3/3 |
| Degraded | 17/30 | — |
| Coverage | 43.3% | — |
| Unsupported diagnoses | 0 | — |
| Abstention precision / recall | Undefined / 0 | — |
| Retrieval Recall@3 / MRR | 1.0 / 1.0 | — |

Retrieval found the expected advice, but 14 diagnosable and all three ambiguous cases had no accepted model response. A degraded result earns no abstention credit. The aggregate report does not distinguish every invalid citation, rejected proposal and model transport error. The small model and narrow taxonomy limit generalization. No conclusion about larger models, production accuracy or elimination of hallucinations follows. Reproduce with the 0.5B settings in [the model guide](../docs/models.md) and `docker compose exec -T feedback caldera eval`. These historical runs predate the [completed local three-arm token trial](audit.md#three-arm-token-benchmark).

## Deterministic engine

[Windows run, seed 842](investigation.json) used Python 3.11.5 and simulated generation. Run `uv run caldera eval` from the repository root in offline mode to reproduce. Timings vary with hardware.

| Check | Observed | Scope |
| --- | ---: | --- |
| Development | 10 cases | Seven diagnoses and three inconclusive results |
| Held-out initiating service and family | 27/27 | Scripted gate and provider |
| Correct abstentions | 3/3 | Three ambiguous examples only |
| Retrieval Recall@3 and MRR | 1.0 and 1.0 | Small synthetic runbook corpus |
| Stack traces | 10,000 into 5 templates and 5 clusters | Five distinct error codes, zero missed and false pairs |
| Verified exact signatures | 1,000/1,000 | In-memory p95 of 0.0918 ms |
| Changed deployments | 0 false hits in 100 | In-memory negative controls |

The simulated provider receives the rule-derived candidate directly. Its scores demonstrate logic consistency and cannot measure general model quality. The duplicate fixture makes each fault family distinguishable by code. Its five trace groups do not measure persisted incident count. The warm timer starts with the prepared representation and includes evidence checks. It excludes broker, gateway and network time.

## Reliability and footprint

[Verified stack run](https://github.com/guna2007/CALDERA/actions/runs/52267313512) built from a fresh checkout. The service integration test replayed one webhook 16 times across eight threads, checked one returned identity and a conflicting payload, correlated three services, isolated another failure and submitted reviews. A separate drill stopped RabbitMQ and Redis and accepted an alert. It blocked revision persistence, killed the worker, then checked two distinct revisions after lease recovery. The live browser test passed through both API proxies. The rollback drill used different tags of the same builds and an unchanged schema.

A single post-drill Docker sample on that 15.61 GiB runner showed 84.37 MiB for gateway, 100.9 for worker, 80.08 for feedback, 50.61 for PostgreSQL, 86.16 for RabbitMQ and 4.145 for Redis. This is neither peak memory nor a host sizing guarantee. Model and proxy memory are excluded.

## Reproduction

Use a fresh project with free loopback ports and no other traffic. Run from the repository root. Keep live credentials, unrelated volumes and production hosts out of all tests.

```sh
export COMPOSE_PROJECT_NAME="bench$(date +%s)"
uv sync --locked
uv run caldera setup
docker compose up --build -d --wait
uv run caldera load
docker compose down
```

The client schedules 60 seconds at 20/s, 600 seconds at 20/s, then 60 seconds at 100/s. Each phase uses a separate synthetic environment and groups one hundred occurrences per service. The p95 includes the HTTP round trip for accepted requests only. The script polls the private database via Compose and reports missing IDs, unfinished work and failed jobs separately. Draining includes the reconciliation query. Retain stdout as JSON for comparison.

See [model setup](../docs/models.md) for the pinned MiniLM assets and optional raw versus basic RAG versus full token experiment. Run `docker compose exec -T feedback python -m caldera.feedback.warm` in a fresh semantic-enabled offline stack to exercise real embeddings, pgvector and Redis. This writes one synthetic verified seed. The [completed local comparison](audit.md#three-arm-token-benchmark) records token counts and a reference-price estimate for the seeded duplicate workload.

## Verified knowledge with semantic processing

[Private stack result](semantic.json) from [the CPU runner](https://github.com/guna2007/CALDERA/actions/runs/52268320515) used real embeddings, a cross-encoder for the seed, a verified synthetic resolution, PostgreSQL vector search and Redis hydration. Generation was simulated. The warm measurement used one verified candidate and excluded the embedder. It measured 5.4071 ms p95 across 1,000 matches, with 1,000 hits and zero false hits across 100 deployment mismatches. Embedding p95 was 14.7305 ms. Percentiles cannot be added to infer end-to-end latency. A larger and more varied knowledge corpus could change these results.

## Historical measurement-backed project bullets

- Implemented transactional webhook ingestion and reconciled 18,000 synthetic requests across steady and burst tests with zero observed loss and 7.89 ms steady p95.
- Grouped 10,000 synthetic stack traces into five persisted incidents and tested broker outages, worker lease recovery and audited dead-letter replay.
- Measured a 5.41 ms p95 verified-knowledge lookup with pgvector and Redis across 1,000 prepared queries, with zero false hits in 100 deployment mismatch controls.

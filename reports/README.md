# Measurement record

All data are synthetic. Each link identifies a distinct measurement boundary. Hosted model billing was disabled.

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

See [model setup](../docs/models.md) for the pinned MiniLM assets and optional raw versus basic RAG versus full token experiment. Run `docker compose exec -T feedback python -m caldera.feedback.warm` in a fresh semantic-enabled offline stack to exercise real embeddings, pgvector and Redis. This writes one synthetic verified seed. The token experiment requires many local generations. No inference cost reduction has been established.

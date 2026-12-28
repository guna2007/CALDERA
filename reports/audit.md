# CALDERA engineering audit · 28 December 2026

The local copy matched all 93 tracked files at [7fe76ea](https://github.com/guna2007/CALDERA/commit/7fe76ea33da6b4cc57c44aef9d150441f429a551) after newline normalization. This report covers the audited changes on top of that revision. All traffic was synthetic and all inference ran locally. The system has no remediation interface.

## Evidence and interpretation

[Machine-readable measurements](audit.json) include failed objectives. I compared the saved historical ingress, stack, semantic and Qwen summaries with the complete JSON objects in the corresponding [Actions logs](README.md). All four matched. The historical Linux CI run and the current Windows Docker Desktop run use different hardware and software versions.

| Experiment | Measurement | Interpretation |
| --- | --- | --- |
| Historical Linux client | 12,000 steady, 6,000 burst, 7.89 ms steady p95 | Four-core runner, simulated generation, HTTP acceptance only |
| First Windows run on original source | 12,000 steady at 34.79 ms p95, 6,000 burst at 2,204.62 ms p95 | Other builds and downloads overlapped. Burst took 99.35 s, so the 100/s target was missed. No missing accepted IDs. |
| Isolated Windows rerun | 12,000 steady at 27.92 ms p95, 5,968 accepted and 32 throttled in the 6,000-request burst | All 17,968 steady and burst accepted IDs reached completed incidents. Burst p95 was 35.58 ms among accepted responses and it drained in 11.63 s. The steady p95 missed 18 ms. |
| Durable replay | All 10,000 records assigned to five completed incidents in 175.04 s | Bypasses HTTP. Five seeded patterns with distinct codes. Zero false or missed template pairs on this simple set. |
| Warm verified reuse | 1,000/1,000 matches, 6.5755 ms p95, no false hits in 100 deployment mismatches | One verified candidate. PostgreSQL vector check, Redis hydration, version check and evidence gate. Generation simulated. Embedding p95 was 17.2117 ms separately. |
| Full cache demo | 5,053 ms from first database receipt to persisted result in one run | Offline exact signature reuse. Includes a five-second collection window. No end-to-end percentile inferred. |
| Offline rules | 27/27 diagnoses and 3/3 abstentions | The deterministic provider receives the candidate. This checks routing and policy only. |
| Qwen 0.5B plus BM25 | 13/27 correct, 0/3 correct abstentions, 17 degraded | 43.3% coverage, 16,675 input and 1,473 output tokens on held-out cases |
| Qwen 0.5B with MiniLM and reranking | 18/27 correct, 0/3 correct abstentions, 12 degraded | 60% coverage, 16,530 input and 1,406 output tokens on held-out cases |

The isolated 60-second warm-up completed all 1,200 requests at 32.92 ms p95. The 600-second steady phase reached 1,200 accepted/min and drained in 1.36 s. The burst ran for 59.99 s. Both measured Windows runs preserved every accepted ID. Two interrupted attempts are retained as partial observations in the JSON and are excluded from latency comparisons. The exact split between any Redis fallback and normal token-bucket denials was unavailable from the request logs.

Both Qwen runs used the same rubric and reused the same small regression suite. Both missed the diagnosis and abstention targets. Neither returned an unsupported diagnosis through the gate. Abstention precision was undefined and recall was zero. Recall@3 and MRR were both 1 on the 27 labeled cases. Five active runbooks mirror the taxonomy. The isolated evaluator ranks dense vectors in memory. The separate warm test exercises PostgreSQL and Redis. These measurements cannot establish accuracy on novel faults, attribute the change to a single component, or establish savings.

## Three-arm token benchmark

The same 10,000 synthetic traces, seed 842, and warmed Qwen 2.5 0.5B `a8b0c5157701` ran through all three arms on the RTX 3050 Laptop GPU. Every call used the same 4,096-input and 512-output token caps with a 4,608-token context. The revised aggregation stage uses typed partial summaries, up to eight per call, and the same one-citation cap as the input batches. The complete comparison took 318.51 seconds and returned 1,379 calls in all.

| Arm | Input tokens | Output tokens | Calls | Aggregation calls | Estimated USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| Raw | 481,099 | 14,075 | 687 | 91 | 0.08060985 |
| Lexical RAG | 503,140 | 12,839 | 687 | 91 | 0.08317440 |
| Clustered hybrid | 1,519 | 84 | 5 | 0 | 0.00027825 |

Clustering reduced total tokens by **99.68%** and the reference-price estimate by **99.65%** versus raw. The estimate uses the [GPT-4o mini rate card](https://developers.openai.com/api/docs/models/gpt-4o-mini) recorded on 28 December 2026 at USD 0.15 per million input tokens and USD 0.60 per million output tokens. Inference ran locally and incurred zero hosted charges. Five repeated templates account for the unusually large reduction. This experiment measures token volume on a duplication-heavy workload. It does not measure equivalent diagnosis quality or establish production savings.

The original CPU run was stopped after 50 calls to switch to the GPU. The GPU cold start exceeded the normal request timeout. The first warmed GPU run reached 160 calls and failed structured-output validation in aggregation. The earlier attempts and their partial counts are retained in the JSON. The completed run uses the same inputs and token limits with the corrected aggregation and citation handling.

Reproduce with the pinned model and MiniLM assets, then run `docker compose exec -e CALDERA_TOKEN_TRIAL=yes feedback python -m caldera.feedback.evaluation` in the local Ollama profile. A private local Compose override with `services.ollama.gpus: all` enables the GPU on a compatible Docker Desktop setup. The timed trial excluded the model warm-up call. [Model setup](../docs/models.md) · [Ollama GPU documentation](https://docs.ollama.com/docker)

## Acceptance review

- **Architecture and persistence.** Three backend processes share one image. PostgreSQL owns alert identity, membership, lease, revision and knowledge constraints. The gateway commits each alert and outbox event together. A separate publisher confirms durable RabbitMQ deliveries. The worker commits the result before acknowledgement. A model request can repeat following a process crash. Concurrency is serialized per environment during assignment. Large bursts can delay small investigations.
- **Signals and evidence.** Tests covered concurrent duplicate delivery, conflicting reuse, an unrelated fault during a cascade, boundaries, missing corroboration, contradicted telemetry, invalid citations and provider deadlines. Fixed permissive signal prefixes, conflicting deployments, commits after the fault and late evidence from a different source. Repeated messages are deduplicated for evidence. The small synthetic vocabulary and trusted source labels limit generalization.
- **Retrieval and feedback.** Tested the real CPU embedder and cross-encoder, version filtering, stale cache rejection and the Redis error path. Limited dense candidates to the same bounded document set as lexical ranking. Changed conflicting second verifications to 409 and invalid supersession to 422. The original active version survives a rejected write. Exact reuse without embeddings remains labeled. The working set is bounded to 500 knowledge chunks plus built-ins.
- **Privacy.** Scoped bearer tokens, body limits and canary tests passed. Expanded redaction and rejected PostgreSQL-incompatible NULs. Fixed malformed envelope requeue loops. Secret matching remains heuristic. A shared review token identifies one principal. No production inputs, hosted calls, external write access or customer data were used.
- **Dashboard.** Replaced generated replay run IDs with actual persisted demo runs. Export now validates the input stream, final revision, score, citations and separate verified cache seed. Tested Vite proxy, rating submission and a real six-case export. All 14 frontend tests passed. A simultaneous 10,000-record backlog exhausted the demo time limit. The export failed safely and succeeded after drain. Run the demo and stress drivers separately.
- **Delivery.** Verified locked dependency installation, two fresh offline Compose projects, migration rerun, proxy image build, merged VM configuration, four deployment unit tests, and local backup and same-schema rollback with two tags of the same image. Windows rehearsal uses atomic pointer files. No cross-version recovery, actual Linux VM, hosted budget charge, GHCR publish or new remote workflow was tested. Local actionlint 1.7.12 accepted all ten workflows.

## Verification status

| Layer | Status | Evidence |
| --- | --- | --- |
| Offline pipeline and recovery | Verified locally | 20 Python tests with integration enabled, repeated migration, outbox reconciliation, broker and Redis loss, worker termination, delayed retry, dead-letter delivery and audited replay |
| Real local inference | Verified on Qwen 0.5B | Real CPU inference, lexical and semantic evaluations, and tested evidence rejection. Both model-quality targets were missed. |
| Live dashboard | Verified locally | Real API connection, demo polling and review submission at desktop and mobile widths. Browser tests separately cover stale revisions and missing backend behavior. |
| Static replay | Verified locally and existing URL checked | All six recordings, evidence links, responsive views and UI controls in Chrome. Replay had no API or external requests with backend services stopped. The public URL is checked separately from the private backend. |
| Local delivery | Verified locally | Both images built, Compose readiness and migrations passed, VM settings validated and same-schema rollback rehearsed with readable backups. |
| Manual remote release and deployment | Implemented, external verification pending | Workflow lint and local preflight passed. Actual release and rollout require authorization, GHCR and a protected VM environment with SSH credentials. |
| Hosted model and stronger model routes | Implemented, live verification pending | Hosted settings and the zero budget are validated locally. A hosted run needs an authorized endpoint, credentials and a nonzero budget. The 3B and stronger routes need the corresponding model artifacts. |

## Known limitations

- Ingestion and investigation share one worker pipeline. A concurrent 10,000-record backlog exhausted the bounded cache-demo wait. The serial export passed. The five-second collection window also dominates end-to-end latency for a light demo.
- The knowledge-reuse benchmark uses one verified prior incident and deployment mismatches as its negative controls. Its p95 applies to a prepared embedding followed by lookup, current-context validation and the evidence gate.
- Synthetic text, deterministic fixtures, the small taxonomy and three ambiguous cases limit generalization. Heuristic redaction needs review before use with real records. The review token identifies one configured principal.
- The historical CI measurements refer to the linked runs. See [Actions](https://github.com/guna2007/CALDERA/actions) for later checks and [the public replay](https://guna2007.github.io/CALDERA/) for the portfolio demo.

See [setup and service map](../README.md), [model revisions and price references](../docs/models.md), [benchmark commands](README.md), and [deployment and rollback](../docs/deployment.md). Use a fresh project for repeat measurements. Keep the default zero budget and private endpoints.

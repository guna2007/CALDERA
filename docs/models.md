# Investigation modes

CALDERA starts in `offline` mode. It never pulls weights on startup. A deterministic provider exercises the same result validator and evidence gate as a model. Its scripted diagnoses cannot demonstrate AI accuracy or billed savings. Only synthetic inputs belong in these demonstrations.

| Mode | Generation | Retrieval and reuse |
| --- | --- | --- |
| `offline` | Simulated proposal, no external calls | BM25 and exact verified signatures by default |
| `ollama` | Local structured generation over private HTTP | The same retrieval path, with optional embeddings |
| `openai` | Guarded Chat Completions adapter, disabled by default | Hosted opt-in would transmit selected synthetic evidence |
| Model unavailable | Degraded investigation, no asserted cause | Current observations and available passages remain visible |

## Local setup

After running `uv run caldera setup`, install the optional semantic dependencies and fetch only model configuration, vocabulary and safetensors files. This step requires network access. CPU is sufficient. The Linux x86-64 image locks the CPU wheel from the [official PyTorch CPU index](https://download.pytorch.org/whl/cpu/torch/). PyTorch wheels, model downloads and Docker layers need additional space beyond the weights.

```sh
uv sync --locked --extra semantic
uv run --extra semantic python -m caldera.worker.knowledge
```

Mount the resulting ignored `.models` directory read-only. The Compose file already does this. Set `SEMANTIC=1` in the local ignored `.env` file before rebuilding. Leave `CALDERA_MODE=offline` for deterministic generation with semantic retrieval. Restart processes after changing assets. The semantic check uses the same model revisions with a private PostgreSQL and Redis stack. The following Apache-2.0 model revisions are pinned in code.

| Purpose | Official registry | Revision |
| --- | --- | --- |
| 384-dimensional normalized embeddings | [sentence-transformers/all-MiniLM-L6-v2](https://huggingface.co/api/models/sentence-transformers/all-MiniLM-L6-v2) | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` |
| Passage reranking | [cross-encoder/ms-marco-MiniLM-L6-v2](https://huggingface.co/api/models/cross-encoder/ms-marco-MiniLM-L6-v2) | `233902d25c440f23af6f7d6e94d2946bac0bee0a` |

For a smaller CPU run, use [Qwen 2.5 0.5B](https://ollama.com/library/qwen2.5:0.5b), Apache 2.0, 398 MB, Q4_K_M, ID prefix `a8b0c5157701`. The isolated inference check uses this variant. Substitute `qwen2.5:0.5b` in the commands and settings below. Inspect the ID before inference. A small model can produce structurally valid but incorrect results. The engine rejects unsupported diagnoses and unknown citations even when the model repeats them.

For the larger local generation option, first review the [Qwen 2.5 3B registry and research license](https://registry.ollama.com/library/qwen2.5:3b). The 1.9 GB Q4_K_M entry inspected has digest prefix `357c53fb659c`. Allow extra RAM for context and runtime overhead. The tag can move. Check the listed ID after pulling and retain a record of the actual ID used. Only proceed with a compatible license and the expected revision.

```sh
docker compose --profile models up -d ollama
docker compose exec ollama ollama pull qwen2.5:3b
docker compose exec ollama ollama list
```

Set `CALDERA_MODE=ollama` and `OLLAMA_MODEL=qwen2.5:3b` in `.env`. Optionally set `OLLAMA_STRONG_MODEL` to another installed local model for multi-service or uncertain cases. Start the application and verify the reported route.

```sh
docker compose --profile models up --build -d
uv run caldera demo
docker compose --profile models stats --no-stream
```

The [Ollama chat API](https://docs.ollama.com/api/chat) receives a schema, deterministic temperature, at most 512 generated tokens and a 4,608-token context. Input text is capped conservatively by UTF-8 bytes with space for framing. The provider must report at most 4,096 prompt tokens. The two-call limit includes a correction or retry. A circuit opens for 30 seconds after three consecutive transient errors. A missing model or invalid final answer produces a degraded outcome. There is no paid fallback.

## Evidence and limitations

The worker takes deduplicated logs from the incident snapshot. It queries only the additional synthetic streams present, such as metrics, trace edges and commits. The read-only tool outputs have typed fields and the model sees no execution interface. A supported fault prefix, a distinct matching metric, ordering and origin contribute 40, 25, 20 and 15 points. The model must cite the matching evidence and every downstream edge. Contradictions prevent diagnosis. A client controlling multiple synthetic sources could forge signals. Source labels alone are insufficient for trust in a real monitoring environment.

A verified record is reusable only when service, deployment, environment, normalized signature, corroboration and cause agree. Redis holds short-lived hydrated entries. PostgreSQL checks active records and knowledge version on each lookup. With semantic assets, the database additionally requires cosine similarity of at least 0.95. Historical records indexed without embeddings remain eligible for lexical retrieval. Only a freshly verified record indexed with embeddings can participate in vector reuse. MemoryStore is limited to isolated evaluation and tests and uses exact context matching.

## Reproducing the measurements

```sh
uv run caldera eval
uv run python -m caldera.feedback.evaluation
```

The second command is the isolated evaluator used for [the recorded summary](../reports/investigation.json). Run from the checkout. The evaluator reads the gold file only after generating every result. It creates a new in-memory store per case, uses a fixed seed for the 10,000 duplicate records and separately measures 1,000 warm requests plus 100 deployment mismatches. The fixture repeats five fault patterns with deliberately distinct error codes. The held-out set changes symptoms and services within a small, known taxonomy. Its three ambiguous cases provide little statistical evidence. The in-memory timings exclude broker, database, gateway and Redis. The persisted incident count and end-to-end latency therefore remain unknown.

For the optional slow token experiment, install semantic assets, enable the local Ollama profile and run the following command. It submits many local generations and aggregates up to eight partial summaries per call. Each arm uses the same prompt, model, and one-citation output schema. Raw and lexical RAG batch the same uncollapsed events. The clustered arm processes those events before generation. Keep other inference jobs idle while measuring. Raw, lexical RAG and clustered hybrid arms use the same seeded records, model and generation caps. Errors preserve partial counts. The cost estimate uses a reference price and does not imply payment.

```sh
docker compose exec -e CALDERA_TOKEN_TRIAL=yes feedback python -m caldera.feedback.evaluation
```

## Hosted adapter protections

The [GPT-4o mini model page](https://developers.openai.com/api/docs/models/gpt-4o-mini) lists structured outputs, function calling and standard input/output rates of USD 0.15 and USD 0.60 per million text tokens, respectively, checked 2026-12-28. See [structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=chat). No quota or account access was assumed. The project has no configured hosted credentials. Grok, Groq and Google AI Pro are outside this adapter.

An owner-approved worker configuration must explicitly set all of `CALDERA_MODE=openai`, `CALDERA_ALLOW_HOSTED=yes`, `CALDERA_APPROVED_ENDPOINT=https://api.openai.com/v1/chat/completions`, `CALDERA_RATE_ACK=gpt-4o-mini:0.15:0.60`, an integer `CALDERA_BUDGET_CENTS` above zero and a securely injected `OPENAI_API_KEY`. Compose intentionally omits these secrets. Recheck account access, rates, quotas and transmission approval before opting in. A separate PostgreSQL transaction reserves USD 0.0009216 per attempt at the stated caps. It keeps the reservation on failure and never automatically resets the cumulative ledger. This bounds spending at the acknowledged rates, which require operator review if provider pricing changes. The isolated evaluator refuses hosted providers.

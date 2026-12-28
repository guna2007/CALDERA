"""Isolated PostgreSQL, Redis and real MiniLM warm-path benchmark."""

import asyncio
import json
import os
import platform
from time import perf_counter

from caldera.feedback.evaluation import percentile
from caldera.shared.db import cache, factory, uid
from caldera.worker import engine, knowledge, signals


async def benchmark():
    if os.environ.get("CALDERA_MODE", "offline") != "offline":
        raise ValueError("Use offline generation with local semantic assets")
    if not knowledge.models():
        raise RuntimeError("Missing semantic assets")
    redis = cache()
    await redis.ping()
    namespace = "benchmark-" + uid()
    seed = [dict(a, environment=namespace, id=uid()) for a in engine.scenario("pool")]
    # Preload both models before starting any timed sample.
    knowledge.builtin_vectors()
    knowledge.models()[1].predict([("warm", "warm")])
    async with factory().begin() as session:
        prior = await engine.investigate(uid(), 1, seed, session=session, redis=redis)
        if not prior["passages"] or prior["limitations"] or not prior["root_cause"]:
            raise RuntimeError(prior["limitations"])
        await knowledge.verify(
            session,
            seed,
            prior,
            {
                "verified": True,
                "reviewer": "benchmark",
                "corrected_cause": prior["root_cause"],
                "resolution": "Reviewed idle connections",
                "evidence_ids": prior["evidence_ids"],
            },
        )
    times = []
    embeddings = []
    hits = false_reuse = 0
    async with factory()() as session:
        version = await knowledge.current(session)
        for n in range(-1, 1100):
            rows = [dict(a, id=uid(), trace_id=str(n)) for a in seed]
            if n >= 1000:
                rows = [dict(a, deployment_id="different") for a in rows]
            start = perf_counter()
            vector = knowledge.embed([knowledge.query_for(rows)])[0]
            prepared = perf_counter()
            evidence = engine.collect(rows)
            cause, points, refs, conflicts = signals.assess(evidence)
            limits = []
            match = await knowledge.fetch_previous_incidents(
                session, redis, rows, vector, cause, uid(), limits
            )
            accepted = bool(match and signals.allowed(points, conflicts, bool(refs)))
            elapsed = (perf_counter() - prepared) * 1000
            if limits:
                raise RuntimeError(limits)
            if n == -1:
                key = f"caldera:verified:{prior['incident_id']}:{version}"
                if not await redis.exists(key):
                    raise RuntimeError("Cache was not hydrated")
            elif n < 1000:
                times.append(elapsed)
                embeddings.append((prepared - start) * 1000)
                hits += accepted
            else:
                false_reuse += accepted
    return {
        "storage": "PostgreSQL pgvector + Redis",
        "generation": "simulated",
        "revisions": knowledge.REVISIONS,
        "python": platform.python_version(),
        "cpu": platform.processor(),
        "cores": os.cpu_count(),
        "positive_requests": len(times),
        "hits": hits,
        "controls": 100,
        "false_hits": false_reuse,
        "embedding_p95_ms": percentile(embeddings),
        "warm_p95_ms": percentile(times),
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(benchmark())))

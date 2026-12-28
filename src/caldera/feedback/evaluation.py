"""Reproducible, synthetic and isolated engine measurements. Never selects hosted inference."""

import asyncio
import hashlib
import json
import os
import platform
import random
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter

from caldera.worker import engine, knowledge, providers, signals

SEED = 842
START = datetime(2026, 1, 1, tzinfo=UTC)


def materialize(case, number):
    service, log, metric, *edges = case
    events = [(service, "synthetic", log)]
    if metric:
        events.append((service, "metrics", metric))
    if edges:
        events.extend((s, "traces", f"Timeout waiting for {service}") for s in edges[0])
    return [
        {
            "service": s,
            "source": source,
            "message": message,
            "environment": f"case-{number}",
            "severity": "critical",
            "trace_id": f"trace-{number}",
            "deployment_id": "build-83",
            "occurred_at": (START + timedelta(seconds=i)).isoformat(),
            "id": f"{number}-{i}",
        }
        for i, (s, source, message) in enumerate(events)
    ]


def evaluate_answers(results, answers):
    counts = Counter(
        {
            name: 0
            for name in (
                "correct",
                "miss",
                "diagnosed",
                "abstained",
                "degraded",
                "correct_abstentions",
                "unsupported",
                "retrieved",
            )
        }
    )
    reciprocal = 0.0
    expected = sum(a is not None for a in answers)
    ambiguous = len(answers) - expected
    for result, answer in zip(results, answers, strict=True):
        if result["outcome"] == "inconclusive":
            counts["abstained"] += 1
            counts["correct_abstentions"] += int(answer is None)
        elif result["outcome"] == "diagnosed":
            counts["diagnosed"] += 1
            if answer is None or result["root_cause"] != f"{answer[0]}: {answer[1]}":
                counts["unsupported"] += 1
        else:
            counts["degraded"] += 1
        if answer:
            correct = result["root_cause"] == f"{answer[0]}: {answer[1]}"
            counts["correct" if correct else "miss"] += 1
            if answer[2] in result["runbook_ids"][:3]:
                reciprocal += 1 / (1 + result["runbook_ids"].index(answer[2]))
                counts["retrieved"] += 1
    return dict(
        counts,
        diagnosable=expected,
        ambiguous=ambiguous,
        coverage=counts["diagnosed"] / len(answers),
        abstention_precision=(
            counts["correct_abstentions"] / counts["abstained"] if counts["abstained"] else None
        ),
        abstention_recall=counts["correct_abstentions"] / ambiguous,
        recall_at_3=counts["retrieved"] / expected,
        mrr=reciprocal / expected,
    )


def percentile(samples):
    return round(sorted(samples)[(95 * len(samples) - 1) // 100], 4) if samples else None


async def warm(case):
    store = engine.MemoryStore()
    seed = materialize(case, 0)
    result = await engine.investigate("seed", 1, seed, session=store)
    if result["outcome"] != "diagnosed":
        return {"status": "unavailable", "reason": "Seed was not diagnosed"}
    await engine.verify(
        store,
        seed,
        result,
        {
            "verified": True,
            "reviewer": "synthetic-reviewer",
            "corrected_cause": result["root_cause"],
            "evidence_ids": result["evidence_ids"],
            "resolution": "Verified pool budget and idle session count.",
        },
    )
    timings, embeddings, engine_times = [], [], []
    hits = false_hits = 0
    for i in range(1100):
        rows = [dict(a, id=f"{i}-{j}", trace_id=f"r{i}") for j, a in enumerate(seed)]
        if i >= 1000:
            rows = [dict(a, deployment_id="unrelated") for a in rows]
        vector = None
        if knowledge.models():
            start = perf_counter()
            vector = knowledge.embed([knowledge.query_for(rows)])[0]
            embeddings.append((perf_counter() - start) * 1000)
        start = perf_counter()
        evidence = engine.collect(rows)
        cause, points, refs, conflicts = signals.assess(evidence)
        prior = await knowledge.fetch_previous_incidents(
            store, None, rows, vector, cause, f"run-{i}", []
        )
        hit = bool(prior and signals.allowed(points, conflicts, bool(refs)))
        if i < 1000:
            timings.append((perf_counter() - start) * 1000)
            hits += int(hit)
            begin = perf_counter()
            await engine.investigate(f"run-{i}", 1, rows, session=store)
            engine_times.append((perf_counter() - begin) * 1000)
        else:
            false_hits += int(hit)
    return {
        "storage": "isolated memory, exact signature",
        "matching_requests": len(timings),
        "p95_ms": percentile(timings),
        "hits": hits,
        "mismatch_controls": 100,
        "false_hits": false_hits,
        "embedding_p95_ms": percentile(embeddings),
        "engine_p95_ms": percentile(engine_times),
        "alert_to_result_p95_ms": None,
    }


def stack_inputs():
    rng = random.Random(SEED)
    rows = []
    for i in range(10000):
        label = rng.randrange(5)
        fault = list(signals.FAMILIES.values())[label][0]
        message = f"{fault} E{500 + label} request={i}"
        rows.append(
            {
                "id": f"log-{i}",
                "source": "synthetic",
                "environment": "batch",
                "service": "orders",
                "message": message,
                "stack_trace": f"{message}\n  at checkout.submit(order={i})",
                "trace_id": f"trace-{label}",
                "occurred_at": (START + timedelta(milliseconds=i)).isoformat(),
            }
        )
    return rows


def compression(rows):
    start = perf_counter()
    groups = signals.cluster(rows, knowledge.embed if knowledge.models() else None)
    # A trace ID is ground truth here. Compute pair errors using cluster membership.
    by_template = defaultdict(Counter)
    for a in rows:
        by_template[signals.template(a["message"])][a["trace_id"]] += 1

    def pairs(n):
        return n * (n - 1) // 2

    n_predicted = sum(pairs(g["count"]) for g in groups)
    n_truth = sum(pairs(v) for v in Counter(a["trace_id"] for a in rows).values())
    # Unique error codes in this fixture make semantic cross-template merging incompatible.
    assert len(by_template) == len(groups)
    true_pairs = sum(pairs(n) for c in by_template.values() for n in c.values())
    return {
        "raw": len(rows),
        "unique_templates": len(by_template),
        "clusters": len(groups),
        "trace_groups": len({a["trace_id"] for a in rows}),
        "persisted_incidents": None,
        "missed_pairs": n_truth - true_pairs,
        "false_pairs": n_predicted - true_pairs,
        "elapsed_ms": round((perf_counter() - start) * 1000, 3),
    }


async def token_trial(rows):
    """Optional slow Ollama-only experiment, with identical byte bounds for all arms."""
    if os.getenv("CALDERA_MODE") != "ollama" or os.getenv("CALDERA_TOKEN_TRIAL") != "yes":
        return {"status": "unrun", "reason": "Requires explicit local Ollama trial"}
    if not knowledge.models():
        return {"status": "unrun", "reason": "Missing semantic models"}
    model = providers.model_for("ollama", False)
    totals = {}
    for mode in ("raw", "basic_rag", "full"):
        counts = Counter(input=0, output=0, calls=0, aggregation_calls=0)

        async def call(batch, aggregate=False, counts=counts):
            messages = [
                {"role": "system", "content": providers.SYSTEM},
                {"role": "user", "content": json.dumps(batch)},
            ]
            if sum(len(m["content"].encode()) for m in messages) > 3500:
                raise ValueError("Context overflow")
            answer, inp, out = await providers.remote("ollama", model, messages, None)
            counts.update(input=inp, output=out, calls=1, aggregation_calls=int(aggregate))
            return providers.Proposal.model_validate_json(answer).model_dump()

        try:
            for trace in sorted({a["trace_id"] for a in rows}):
                events = [a for a in rows if a["trace_id"] == trace]
                lines = [{"id": a["id"], "message": a["stack_trace"]} for a in events]
                books = []
                if mode != "raw":
                    vector = (
                        knowledge.embed([knowledge.query_for(events)])[0]
                        if mode == "full"
                        else None
                    )
                    books = [
                        p.model_dump()
                        for p in await knowledge.search_runbooks(
                            engine.MemoryStore(), events, vector, []
                        )
                    ]
                if mode == "full":
                    lines = signals.cluster(events, knowledge.embed)
                batch = []
                partials = []
                for line in lines:
                    if len(json.dumps([*batch, line])) > 1800:
                        partials.append(await call({"events": batch, "runbooks": books}))
                        batch = []
                    batch.append(line)
                partials.append(await call({"events": batch, "runbooks": books}))
                while len(partials) > 1:
                    reduced = []
                    for i in range(0, len(partials), 2):
                        reduced.append(await call({"partial_results": partials[i : i + 2]}, True))
                    partials = reduced
        except Exception as exc:  # noqa: BLE001 - preserve partial counters from any failed arm
            return {
                "status": "incomplete",
                "arm": mode,
                "completed": totals,
                "partial": dict(counts),
                "error": type(exc).__name__,
            }
        counts["estimated_usd"] = (counts["input"] * 150 + counts["output"] * 600) / 1e9
        totals[mode] = dict(counts)
    baseline = totals["raw"]["estimated_usd"]
    return {
        "status": "measured local tokens",
        "model": model,
        "arms": totals,
        "price_reference": "GPT-4o mini 2026-12-28, $0.15/$0.60 per million input/output",
        "estimated_reduction": 1 - totals["full"]["estimated_usd"] / baseline if baseline else None,
    }


async def evaluate():
    mode = os.getenv("CALDERA_MODE", "offline")
    if mode not in ("offline", "ollama"):
        raise ValueError("Evaluation supports offline and local inference only")
    cases = json.loads((knowledge.FIXTURES / "cases.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(Path(signals.__file__).read_bytes()).hexdigest()
    start = perf_counter()
    runs = {}
    for split in ("development", "held_out"):
        runs[split] = [
            await engine.investigate(f"{split}-{i}", 1, materialize(case, i))
            for i, case in enumerate(cases[split])
        ]
    # Access the answer file only after all investigations have returned.
    gold = json.loads((knowledge.FIXTURES / "gold.json").read_text(encoding="utf-8"))
    versions = {}
    for name in ("pydantic", "httpx", "sentence-transformers"):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = None
    rows = stack_inputs()
    return {
        "seed": SEED,
        "platform": platform.system(),
        "cpu": platform.processor(),
        "cores": os.cpu_count(),
        "python": platform.python_version(),
        "versions": versions,
        "mode": mode,
        "model": providers.model_for(mode, False),
        "strong_model": providers.model_for(mode, True),
        "semantic": bool(knowledge.models()),
        "rubric_sha256": digest,
        "development": dict(Counter(r["outcome"] for r in runs["development"])),
        "interpretation": "Simulated logic checks only"
        if mode == "offline"
        else "Local inference on synthetic cases",
        "held_out": evaluate_answers(runs["held_out"], gold),
        "compression": compression(rows),
        "warm": await warm(cases["development"][0]),
        "token_trial": await token_trial(rows),
        "elapsed_seconds": round(perf_counter() - start, 3),
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(evaluate()), indent=2))

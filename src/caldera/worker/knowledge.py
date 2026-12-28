"""Versioned knowledge, semantic adapters and strictly contextual reuse."""

import asyncio
import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from threading import Lock

from .signals import Strict, event_template, template

REVISIONS = {
    "sentence-transformers/all-MiniLM-L6-v2": "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    "cross-encoder/ms-marco-MiniLM-L6-v2": "233902d25c440f23af6f7d6e94d2946bac0bee0a",
}
MODEL_DIR = Path(os.getenv("CALDERA_MODELS", ".models"))
FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
LOCK = Lock()


def download():
    from huggingface_hub import snapshot_download

    for model, revision in REVISIONS.items():
        snapshot_download(
            model,
            revision=revision,
            local_dir=MODEL_DIR / revision,
            allow_patterns=["*.json", "*.txt", "model.safetensors"],
        )


@lru_cache(maxsize=1)
def _models():
    paths = [MODEL_DIR / rev for rev in REVISIONS.values()]
    if not all((p / "model.safetensors").exists() for p in paths):
        return None
    try:
        from sentence_transformers import CrossEncoder, SentenceTransformer

        return (
            SentenceTransformer(str(paths[0]), device="cpu", local_files_only=True),
            CrossEncoder(str(paths[1]), device="cpu", local_files_only=True),
        )
    except (ImportError, RuntimeError, ValueError, OSError):
        return None


def models():
    with LOCK:
        return _models()


def embed(texts):
    return models()[0].encode(texts, normalize_embeddings=True, show_progress_bar=False).tolist()


def chunks(text):
    tokenizer = models()[0].tokenizer if models() else None
    tokens = tokenizer.encode(text, add_special_tokens=False) if tokenizer else text.split()
    for start in range(0, len(tokens), 150):
        section = tokens[start : start + 180]
        yield tokenizer.decode(section) if tokenizer else " ".join(section)
        if start + 180 >= len(tokens):
            break


class Passage(Strict):
    id: str
    text: str


@dataclass
class MemoryStore:
    """Isolated storage for offline smoke tests, never a fallback for a failed database."""

    rows: list = field(default_factory=list)


def sql(statement):
    from sqlalchemy import text

    return text(statement)


def context(alerts):
    deployments = {a.get("deployment_id") for a in alerts}
    services = {a["service"] for a in alerts}
    signature = "\n".join(sorted({event_template(a) for a in alerts}))
    return {
        "env": alerts[0]["environment"],
        "svc": alerts[0]["service"],
        "dep": next(iter(deployments)) if len(deployments) == len(services) == 1 else None,
        "sig": sha256(signature.encode()).hexdigest(),
    }


async def verify(session, alerts, result, review):
    if not review.get("verified"):
        return
    if not (
        review.get("reviewer")
        and (review.get("corrected_cause") or "").strip()
        and (review.get("resolution") or "").strip()
        and review.get("evidence_ids")
        and set(review["evidence_ids"]) <= {e["id"] for e in result["evidence"]}
    ):
        raise ValueError("Incomplete verification")
    ctx = context(alerts)
    cause = review["corrected_cause"]
    summary = f"{cause}. Resolution: {review['resolution']}"
    parts = list(chunks(summary))
    vectors = (
        await asyncio.to_thread(embed, [query_for(alerts), *parts])
        if models()
        else [None] * (len(parts) + 1)
    )
    row = dict(
        **ctx,
        incident=result["incident_id"],
        revision=result["revision"],
        cause=cause,
        summary=summary,
        provenance=json.dumps(
            {
                "reviewer": review["reviewer"],
                "revision": result["revision"],
                "evidence_ids": review["evidence_ids"],
            }
        ),
        vec=str(vectors[0]) if vectors[0] else None,
    )
    old = review.get("supersede")
    if isinstance(session, MemoryStore):
        if any(
            r["incident"] == row["incident"] and r["revision"] == row["revision"]
            for r in session.rows
        ):
            return
        if old:
            for r in session.rows:
                if r["incident"] == old and r["env"] == row["env"] and r["svc"] == row["svc"]:
                    r["active"] = False
        session.rows.append(dict(**row, version=len(session.rows) + 1, active=True, parts=parts))
        return
    # Caller owns the transaction. Serialize version allocation through commit.
    await session.execute(sql("SELECT pg_advisory_xact_lock(293167155)"))
    version = (
        await session.execute(
            sql("""
        INSERT INTO knowledge(incident_id,revision,environment,service,deployment,signature,cause,summary,provenance,embedding)
        VALUES(:incident,:revision,:env,:svc,:dep,:sig,:cause,:summary,CAST(:provenance AS jsonb),CAST(:vec AS vector))
        ON CONFLICT(incident_id,revision) DO NOTHING RETURNING version"""),
            row,
        )
    ).scalar()
    if not version:
        return
    for i, part in enumerate(parts):
        await session.execute(
            sql("""
            INSERT INTO knowledge_chunks VALUES(:version,:part,:content,CAST(:vec AS vector))"""),
            {
                "version": version,
                "part": i,
                "content": part,
                "vec": str(vectors[i + 1]) if vectors[i + 1] else None,
            },
        )
    if old:
        retired = await session.execute(
            sql("""
            UPDATE knowledge SET active=false WHERE incident_id=:old AND environment=:env
              AND service=:svc AND active AND version<:version RETURNING version"""),
            dict(**ctx, old=old, version=version),
        )
        if not retired.first():
            raise ValueError("No active document in this service and environment")


def query_for(alerts):
    return " ".join(dict.fromkeys(template(a["message"])[:180] for a in alerts))[:512]


def terms(text):
    return re.findall(r"\w+", text.casefold())


@lru_cache(maxsize=32)
def index(version, docs):
    frequencies = [Counter(terms(body)) for _, body in docs]
    counts = Counter(t for freq in frequencies for t in freq)
    lengths = [sum(f.values()) for f in frequencies]
    mean = sum(lengths) / max(1, len(docs)) or 1
    return frequencies, counts, lengths, mean


def bm25(version, docs, query):
    frequencies, counts, lengths, mean = index(version, docs)
    scores = {}
    for (key, _), freq, length in zip(docs, frequencies, lengths, strict=True):
        scores[key] = sum(
            math.log((len(docs) + 1) / (counts[t] + 0.5))
            * freq[t]
            * 2.5
            / (freq[t] + 1.5 * (0.25 + 0.75 * length / mean))
            for t in sorted(set(terms(query)))
            if freq[t]
        )
    return [key for key in sorted(scores, key=scores.get, reverse=True) if scores[key] > 0][:10]


def fuse(*rankings):
    scores = Counter()
    for ranking in rankings:
        for rank, key in enumerate(ranking[:10], 1):
            scores[key] += 1 / (60 + rank)
    return [key for key, _ in scores.most_common(10)]


@lru_cache(maxsize=1)
def runbooks():
    return json.loads((FIXTURES / "runbooks.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def builtin_vectors():
    docs = [r for r in runbooks() if r["active"]]
    return dict(zip([r["id"] for r in docs], embed([r["text"] for r in docs]), strict=True))


async def current(session):
    if isinstance(session, MemoryStore):
        return len(session.rows)
    return (
        await session.execute(sql("SELECT coalesce(max(version),0) FROM knowledge"))
    ).scalar_one()


async def search_runbooks(session, alerts, vector, limitations):
    env = alerts[0]["environment"]
    services = {a["service"] for a in alerts}
    docs = {
        r["id"]: r["text"]
        for r in runbooks()
        if r["active"] and r["environment"] in {env, "*"} and r["service"] in services | {"*"}
    }
    builtin = list(docs)
    version = await current(session)
    params = {"env": env, "services": sorted(services)}
    where = """FROM knowledge k JOIN knowledge_chunks c USING(version)
               WHERE active AND environment=:env AND service=ANY(CAST(:services AS text[]))"""
    key_sql = "'kb-' || version || '-' || c.part"
    if isinstance(session, MemoryStore):
        for row in session.rows[-500:]:
            if row["active"] and row["env"] == env and row["svc"] in services:
                docs.update({f"kb-{row['version']}-{i}": t for i, t in enumerate(row["parts"])})
    else:
        rows = await session.execute(
            sql(f"SELECT {key_sql}, content {where} ORDER BY version DESC, c.part LIMIT 500"),
            params,
        )
        docs.update(dict(rows.all()))
    query = query_for(alerts)
    lexical = bm25(version, tuple(docs.items()), query)
    semantic = []
    if vector is not None:
        try:
            if isinstance(session, MemoryStore):
                vectors = await asyncio.to_thread(embed, list(docs.values()))
                semantic = sorted(
                    docs,
                    key=lambda k: sum(x * y for x, y in zip(vector, vectors[list(docs).index(k)])),
                    reverse=True,
                )[:10]
            else:
                vectors = await asyncio.to_thread(builtin_vectors)
                values = ",".join(f"(:k{i},CAST(:v{i} AS vector))" for i in range(len(builtin)))
                for i, key in enumerate(builtin):
                    params.update({f"k{i}": key, f"v{i}": str(vectors[key])})
                # A failed distance operator must not poison the parent transaction.
                async with session.begin_nested():
                    ranked = await session.execute(
                        sql(f"""
                      WITH ranked(key,embedding) AS (
                        VALUES {values} UNION ALL
                        SELECT {key_sql}, c.embedding {where} AND c.embedding IS NOT NULL
                        AND {key_sql}=ANY(CAST(:keys AS text[]))
                      ) SELECT key FROM ranked ORDER BY embedding <=> CAST(:q AS vector),key LIMIT 10"""),
                        dict(**params, q=str(vector), keys=list(docs)),
                    )
                    semantic = [key for key in ranked.scalars() if key in docs]
        except Exception:  # noqa: BLE001 - isolate optional driver and vector operator failures
            limitations.append("Vector ranking unavailable. Lexical retrieval only.")
    keys = fuse(lexical, semantic)
    if semantic and keys:
        try:
            scores = await asyncio.to_thread(
                models()[1].predict, [(query, docs[key]) for key in keys]
            )
            keys = [key for _, key in sorted(zip(scores, keys), reverse=True)]
        except (RuntimeError, TypeError, ValueError, OSError):
            limitations.append("Reranking unavailable. Fused order retained.")
    return [Passage(id=key, text=docs[key]) for key in keys[:3]]


async def fetch_previous_incidents(session, redis, alerts, vector, cause, incident, limitations):
    ctx = context(alerts)
    if not cause or not ctx["dep"]:
        return None
    version = await current(session)
    if isinstance(session, MemoryStore):
        prior = next(
            (
                r["incident"]
                for r in reversed(session.rows)
                if r["active"]
                and r["incident"] != incident
                and r["cause"] == cause
                and all(r[k] == v for k, v in ctx.items())
            ),
            None,
        )
    else:
        distance = "AND embedding <=> CAST(:q AS vector) <= 0.05" if vector is not None else ""
        async with session.begin_nested():
            prior = (
                await session.execute(
                    sql(f"""
                SELECT incident_id FROM knowledge WHERE active AND environment=:env
                AND deployment=:dep AND service=:svc AND signature=:sig AND cause=:cause
                AND incident_id<>:incident {distance} ORDER BY version DESC LIMIT 1"""),
                    dict(**ctx, cause=cause, incident=incident, q=str(vector)),
                )
            ).scalar()
    if prior is None:
        return None
    key = f"caldera:verified:{prior}:{version}"
    if redis is not None:
        try:
            cached = await asyncio.wait_for(redis.get(key), 0.25)
            if cached:
                data = json.loads(cached)
                if data.get("incident") != prior or data.get("cause") != cause:
                    return None
                cause = data["cause"]
            else:
                await asyncio.wait_for(
                    redis.set(key, json.dumps({"incident": prior, "cause": cause}), ex=3600), 0.25
                )
        except Exception:  # noqa: BLE001 - Redis errors vary by connector
            limitations.append("Redis unavailable. Checked verified records directly.")
    if version != await current(session):
        return None
    return prior, cause


if __name__ == "__main__":
    download()

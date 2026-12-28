import asyncio
import json

from caldera.feedback.main import submit
from caldera.shared.contracts import Alert, Review
from caldera.shared.db import detail, factory, one, run
from caldera.worker.signals import scenario

from .main import persist


async def replay(rid, name):
    async with factory().begin() as s:
        ids = [
            await persist(s, Alert(**dict(a, environment="demo-" + rid))) for a in scenario(name)
        ]
    while True:
        await asyncio.sleep(0.25)
        async with factory()() as s:
            row = await one(
                s,
                """SELECT min(incident_id) AS i FROM memberships WHERE alert_id=ANY(CAST(:ids AS text[]))
                HAVING count(*)=:n AND count(DISTINCT incident_id)=1""",
                ids=ids,
                n=len(ids),
            )
            if row:
                incident = await detail(s, row.i)
                if incident["status"] == "failed":
                    raise RuntimeError("Investigation failed")
                if incident["result"]:
                    return incident


async def execute(rid, name):
    iid = None
    try:
        async with asyncio.timeout(160):
            if name == "cache":
                prior = await replay(rid, "pool")
                result = prior["result"]
                review = Review(
                    revision=result["revision"],
                    verified=True,
                    rating="helpful",
                    resolve=True,
                    corrected_cause=result["root_cause"],
                    resolution="Confirmed connection budget and released idle sessions",
                    evidence_ids=result["evidence_ids"],
                )
                async with factory().begin() as s:
                    await submit(s, prior["id"], review, "synthetic-reviewer")
            iid = (await replay(rid, name))["id"]
    except Exception as exc:  # noqa: BLE001 - isolate each durable task and report its error type
        print(json.dumps({"event": "demo_failed", "error": type(exc).__name__}))
    async with factory().begin() as s:
        await run(
            s,
            "UPDATE runs SET status=:st,incident_id=:i WHERE id=:r",
            st="completed" if iid else "failed",
            i=iid,
            r=rid,
        )

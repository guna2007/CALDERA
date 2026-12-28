import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import ValidationError

from caldera.shared.contracts import Alert, Demo
from caldera.shared.db import detail, enqueue, factory, one, run, uid
from caldera.shared.http import application, limit, scope
from caldera.worker.signals import event_template

from .relay import relay


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(relay())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = application(lifespan)
read = [Depends(scope("READ"))]


async def persist(s, a):
    key, fp = a.keys()
    body = a.clean()
    aid = uid()
    row = await one(
        s,
        """INSERT INTO alerts(id,dedup,fingerprint,environment,service,occurred_at,trace_id,body,template)
    VALUES(:id,:key,:fp,:env,:service,:dt,:trace,CAST(:body AS jsonb),:template)
    ON CONFLICT(dedup) DO NOTHING RETURNING id""",
        id=aid,
        key=key,
        fp=fp,
        env=body["environment"],
        service=body["service"],
        dt=a.occurred_at,
        trace=body.get("trace_id"),
        body=json.dumps(body),
        template=event_template(body),
    )
    if row:
        await enqueue(s, "alert", aid)
    else:
        old = await one(s, "SELECT id,fingerprint FROM alerts WHERE dedup=:key", key=key)
        if old.fingerprint != fp:
            raise HTTPException(409, "Conflicting external ID")
        aid = old.id
    return aid


@app.post("/v1/alerts", status_code=202, dependencies=[Depends(scope("INGEST"))])
async def ingest(request: Request):
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 262144:
            raise HTTPException(413, "Alert exceeds 256 KiB")
        raw.extend(chunk)
    try:
        a = Alert.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "Malformed alert") from None
    if a.environment.startswith("demo-"):
        raise HTTPException(422, "Reserved environment")
    await limit(a.clean()["source"])
    async with factory().begin() as s:
        aid = await persist(s, a)
    return {"alert_id": aid, "status_url": "/v1/alerts/" + aid}


def found(row):
    if not row:
        raise HTTPException(404, "Unknown record")
    return dict(row)


@app.get("/v1/alerts/{aid}", dependencies=read)
async def alert(aid: str):
    async with factory()() as s:
        return found(
            await one(
                s,
                "SELECT id,body,incident_id FROM alerts LEFT JOIN memberships ON id=alert_id WHERE id=:i",
                i=aid,
            )
        )


@app.get("/v1/incidents/{iid}", dependencies=read)
async def incident(iid: str):
    async with factory()() as s:
        return found(await detail(s, iid))


@app.get("/v1/incidents", dependencies=read)
async def incidents(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0)):
    async with factory()() as s:
        total = (await run(s, "SELECT count(*) FROM incidents")).scalar_one()
        ids = (
            (
                await run(
                    s,
                    "SELECT id FROM incidents ORDER BY created_at DESC,id LIMIT :n OFFSET :k",
                    n=limit,
                    k=offset,
                )
            )
            .scalars()
            .all()
        )
        return {"items": [await detail(s, i) for i in ids], "total": total}


@app.post("/v1/demo-runs", dependencies=[Depends(scope("REVIEW"))], status_code=202)
async def start(demo: Demo, tasks: BackgroundTasks):
    from .demo import execute

    rid = uid()
    async with factory().begin() as s:
        await run(s, "SELECT pg_advisory_xact_lock(8911)")
        await run(
            s,
            "UPDATE runs SET status='failed' WHERE status='running' AND created_at<now()-interval '180 seconds'",
        )
        if await one(
            s, "SELECT id FROM runs WHERE status='running' OR created_at>now()-interval '3 seconds'"
        ):
            raise HTTPException(429, "Another demo recently started")
        await run(s, "INSERT INTO runs(id,scenario) VALUES(:i,:name)", i=rid, name=demo.scenario_id)
    tasks.add_task(execute, rid, demo.scenario_id)
    return {"run_id": rid}


@app.get("/v1/demo-runs/{rid}", dependencies=read)
async def poll(rid: str):
    async with factory()() as s:
        return found(
            await one(
                s,
                """SELECT CASE WHEN status='running' AND created_at<now()-interval '180 seconds'
        THEN 'failed' ELSE status END AS status,incident_id FROM runs WHERE id=:i""",
                i=rid,
            )
        )

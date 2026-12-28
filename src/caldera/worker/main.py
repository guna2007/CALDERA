"""Idempotent assignment, leased investigation and durable redelivery."""

import asyncio
import json
import random
import re
import sys
from datetime import UTC, datetime

from opentelemetry.propagate import extract

from caldera.gateway.relay import connect
from caldera.shared.db import cache, enqueue, factory, one, run, snapshot, uid
from caldera.shared.http import tracer

from .engine import investigate

LEVELS = ["info", "warning", "error", "critical"]


async def assign(s, aid):
    a = await one(s, "SELECT * FROM alerts WHERE id=:a", a=aid)
    if a is None:
        print(json.dumps({"event": "orphan_alert"}))
        return
    await run(s, "SELECT pg_advisory_xact_lock(hashtext(:env))", env=a.environment)
    if await one(s, "SELECT alert_id FROM memberships WHERE alert_id=:a", a=aid):
        return
    # A dependency edge requires an explicit timeout pointing to a direct fault.
    candidate = await one(
        s,
        """SELECT i.* FROM incidents i WHERE i.environment=:env
      AND i.status<>'resolved' AND i.first_at>=CAST(:dt AS timestamptz)-interval '5 minutes'
      AND i.last_at<=CAST(:dt AS timestamptz)+interval '5 minutes'
      AND EXISTS(SELECT FROM memberships m JOIN alerts b ON m.alert_id=b.id
       WHERE m.incident_id=i.id AND (
       b.trace_id=:trace OR (b.service=:svc AND b.template=:t)
       OR (b.template='Timeout waiting for '||:svc AND CAST(:t AS text) ~* :fault)
       OR (:t='Timeout waiting for '||b.service AND b.template ~* :fault)))
      ORDER BY i.last_at DESC,i.id LIMIT 1 FOR UPDATE""",
        env=a.environment,
        dt=a.occurred_at,
        trace=a.trace_id,
        svc=a.service,
        t=a.template,
        fault="^(connection pool exhausted|out of memory|upstream deadline exceeded|incompatible schema|no space left on device)",
    )
    queued = False
    delay = max(0, 5 - (datetime.now(UTC) - a.received).total_seconds())
    if not candidate:
        iid = uid()
        revision = 1
        await run(
            s,
            """INSERT INTO incidents(id,environment,severity,first_at,last_at)
            VALUES(:i,:env,:level,:dt,:dt)""",
            i=iid,
            env=a.environment,
            level=a.body["severity"],
            dt=a.occurred_at,
        )
        queued = True
    else:
        iid = candidate.id
        revision = candidate.revision
        if candidate.status != "collecting" and (
            candidate.status != "queued"
            or await one(
                s,
                "SELECT 1 FROM jobs WHERE incident_id=:i AND revision=:r AND attempts>0",
                i=iid,
                r=revision,
            )
        ):
            seen = await one(
                s,
                """SELECT 1 FROM memberships m JOIN alerts b ON b.id=m.alert_id
                WHERE m.incident_id=:i AND b.service=:svc AND b.template=:t
                AND (b.body->>'deployment_id') IS NOT DISTINCT FROM CAST(:dep AS text)
                AND b.body->>'source'=:source LIMIT 1""",
                i=iid,
                svc=a.service,
                t=a.template,
                dep=a.body.get("deployment_id"),
                source=a.body["source"],
            )
            if not seen:
                revision += 1
                queued = True
        await run(
            s,
            """UPDATE incidents SET revision=:r,first_at=least(first_at,:dt),last_at=greatest(last_at,:dt),
        severity=:level,status=:st WHERE id=:i""",
            r=revision,
            i=iid,
            dt=a.occurred_at,
            level=max(candidate.severity, a.body["severity"], key=LEVELS.index),
            st="collecting" if queued else candidate.status,
        )
    await run(s, "INSERT INTO memberships VALUES(:a,:i,:r)", a=aid, i=iid, r=revision)
    if queued:
        jid = uid()
        await run(
            s,
            """INSERT INTO jobs(id,incident_id,revision,due)
          VALUES(:j,:i,:r,now()+CAST(:d AS float)*interval '1 second')""",
            j=jid,
            i=iid,
            r=revision,
            d=delay,
        )
        await enqueue(s, "job", jid, delay)


async def state(s, job, status):
    await run(
        s,
        "UPDATE incidents SET status=:st WHERE id=:i AND revision=:r AND status<>'resolved'",
        st=status,
        i=job.incident_id,
        r=job.revision,
    )


async def fail(s, job, permanent=False):
    terminal = permanent or job.attempts >= 3
    delay = 0 if terminal else job.attempts + random.uniform(0, 0.25)
    status = "failed" if terminal else "queued"
    await run(
        s,
        """UPDATE jobs SET status=:st,lease=NULL,owner=NULL,
        due=now()+CAST(:d AS float)*interval '1 second' WHERE id=:j""",
        st=status,
        d=delay,
        j=job.id,
    )
    await state(s, job, status)
    await enqueue(s, "failed" if terminal else "job", job.id, delay)


async def process(jid):
    owner = uid()
    async with factory().begin() as s:
        job = await one(
            s,
            """UPDATE jobs SET owner=:owner,status='investigating',attempts=attempts+1,
            lease=now()+interval '75 seconds' WHERE id=:j AND status='queued' AND due<=now() RETURNING *""",
            j=jid,
            owner=owner,
        )
        if not job:
            return
        await state(s, job, "investigating")
        rows = await snapshot(s, job.incident_id, job.revision)
        outage = bool(
            await one(
                s,
                "SELECT id FROM runs WHERE 'demo-'||id=:env AND scenario='outage'",
                env=rows[0]["environment"],
            )
        )
    try:
        async with factory()() as s:
            result = await asyncio.wait_for(
                investigate(
                    job.incident_id, job.revision, rows, session=s, redis=cache(), outage=outage
                ),
                60,
            )
    except Exception as exc:  # noqa: BLE001 - isolate each durable task and report its error type
        print(json.dumps({"event": "job_error", "type": type(exc).__name__}))
        async with factory().begin() as s:
            if await one(
                s, "SELECT id FROM jobs WHERE id=:j AND owner=:o FOR UPDATE", j=jid, o=owner
            ):
                await fail(s, job, isinstance(exc, ValueError))
        return
    async with factory().begin() as s:
        if not await one(
            s,
            "UPDATE jobs SET status='completed',lease=NULL,owner=NULL WHERE id=:j AND owner=:o RETURNING id",
            j=jid,
            o=owner,
        ):
            return
        await run(
            s,
            "INSERT INTO revisions(job_id,result) VALUES(:j,CAST(:b AS jsonb))",
            j=jid,
            b=json.dumps(result),
        )
        for e in result["evidence"]:
            await run(
                s,
                "INSERT INTO evidence VALUES(:j,:e,CAST(:b AS jsonb))",
                j=jid,
                e=e["id"],
                b=json.dumps(e),
            )
        await state(s, job, "completed")


async def maintain():
    while True:
        try:
            async with factory().begin() as s:
                await run(
                    s,
                    "INSERT INTO heartbeat VALUES(1,now()) ON CONFLICT(id) DO UPDATE SET seen=now()",
                )
                await run(
                    s,
                    """UPDATE incidents i SET status='queued' FROM jobs j WHERE i.id=j.incident_id
                 AND i.revision=j.revision AND i.status='collecting' AND j.due<=now()""",
                )
                for job in (
                    await run(
                        s, "SELECT * FROM jobs WHERE lease<now() LIMIT 50 FOR UPDATE SKIP LOCKED"
                    )
                ).mappings():
                    await fail(s, job)
        except Exception as exc:  # noqa: BLE001 - isolate each durable task and report its error type
            print(json.dumps({"event": "maintenance_error", "type": type(exc).__name__}))
        await asyncio.sleep(2)


async def handle(message):
    # Only our own typed, ID-only outbox envelopes are deliverable. Reject
    # malformed data without echoing the body or spinning in a requeue loop.
    if message.type not in {"alert", "job"} or not re.fullmatch(rb"[0-9a-f]{32}", message.body):
        print(json.dumps({"event": "invalid_envelope"}))
        await message.reject(requeue=False)
        return
    async with message.process(requeue=True):
        with tracer.start_as_current_span(
            "consume", context=extract(message.headers or {})
        ) as span:
            ref = message.body.decode()
            if message.type == "alert":
                async with factory().begin() as s:
                    await assign(s, ref)
            else:
                await process(ref)
            print(
                json.dumps(
                    {
                        "event": "processed",
                        "kind": message.type,
                        "trace_id": format(span.get_span_context().trace_id, "032x"),
                    }
                )
            )


async def main():
    if "--health" in sys.argv:
        async with factory()() as s:
            if not await one(s, "SELECT 1 FROM heartbeat WHERE seen>now()-interval '30 seconds'"):
                raise SystemExit(1)
        return
    conn, ch, q = await connect()
    async with conn:
        await ch.set_qos(prefetch_count=4)
        await q.consume(handle)
        await maintain()


if __name__ == "__main__":
    asyncio.run(main())

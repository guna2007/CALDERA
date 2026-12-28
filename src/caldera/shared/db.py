import json
import os
from functools import lru_cache
from uuid import uuid4

from opentelemetry.propagate import inject
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def uid():
    return uuid4().hex


@lru_cache
def factory():
    return async_sessionmaker(
        create_async_engine(
            os.environ["DATABASE_URL"],
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={"timeout": 3, "command_timeout": 15},
        )
    )


@lru_cache
def cache():
    return Redis.from_url(
        os.environ["REDIS_URL"],
        socket_timeout=0.4,
        socket_connect_timeout=0.4,
        retry_on_timeout=False,
    )


async def run(s, sql, **params):
    return await s.execute(text(sql), params)


async def one(s, sql, **params):
    return (await run(s, sql, **params)).mappings().first()


async def enqueue(s, kind, ref, delay=0.0):
    carrier = {}
    inject(carrier)
    await run(
        s,
        """INSERT INTO outbox(kind,ref,context,due)
    VALUES (:kind,:ref,CAST(:ctx AS jsonb),now()+CAST(:delay AS float)*interval '1 second')""",
        kind=kind,
        ref=ref,
        ctx=json.dumps({k: v for k, v in carrier.items() if k == "traceparent"}),
        delay=delay,
    )


async def snapshot(s, i, r):
    return list(
        (
            await run(
                s,
                """SELECT body || jsonb_build_object('id',a.id) FROM alerts a
        JOIN memberships m ON m.alert_id=a.id WHERE incident_id=:i AND revision<=:r ORDER BY occurred_at,a.id""",
                i=i,
                r=r,
            )
        ).scalars()
    )


async def detail(s, i):
    row = await one(
        s, "SELECT id,severity,created_at,status,revision FROM incidents WHERE id=:i", i=i
    )
    if not row:
        return None
    results = list(
        (
            await run(
                s,
                """SELECT result FROM jobs JOIN revisions ON jobs.id=job_id
        WHERE incident_id=:i ORDER BY revision DESC""",
                i=i,
            )
        ).scalars()
    )
    services = list(
        (
            await run(
                s,
                """SELECT DISTINCT service FROM memberships JOIN alerts ON alert_id=id
        WHERE incident_id=:i ORDER BY service""",
                i=i,
            )
        ).scalars()
    )
    current = results.pop(0) if results and results[0]["revision"] == row["revision"] else None
    return dict(row, services=services, result=current, history=results)

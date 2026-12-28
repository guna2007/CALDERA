import asyncio
import json
import os
import secrets
import time
from functools import lru_cache

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from .db import cache, factory, one

trace.set_tracer_provider(TracerProvider())
tracer = trace.get_tracer("caldera")
requests = Counter("caldera_requests", "HTTP requests", ["status"])


def scope(name):
    def check(request: Request):
        token = os.getenv(name + "_TOKEN")
        if not token or not secrets.compare_digest(
            request.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
        ):
            raise HTTPException(401, "Missing or invalid scoped token")
        if sum(os.getenv(k + "_TOKEN") == token for k in ("INGEST", "READ", "REVIEW")) != 1:
            raise HTTPException(503, "Scopes must be distinct")

    return check


def application(lifespan=None):
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def observe(request, call_next):
        with tracer.start_as_current_span("http." + request.method) as span:
            try:
                response = await call_next(request)
            except (SQLAlchemyError, OSError, TimeoutError):
                response = JSONResponse({"detail": "Storage unavailable"}, 503)
            requests.labels(response.status_code).inc()
            print(
                json.dumps(
                    {
                        "event": "request",
                        "status": response.status_code,
                        "trace_id": format(span.get_span_context().trace_id, "032x"),
                    }
                ),
                flush=True,
            )
            return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        return JSONResponse({"detail": "Invalid fields"}, 422)

    @app.get("/health/live")
    async def live():
        return {"status": "alive"}

    @app.get("/health/ready")
    async def ready():
        async with factory()() as s:
            state = await one(
                s,
                """SELECT EXISTS(SELECT FROM heartbeat WHERE seen>now()-interval '30 seconds') AS worker,
             EXISTS(SELECT FROM outbox WHERE sent IS NULL AND due<now()-interval '15 seconds') AS backlog""",
            )
        degraded = [] if state["worker"] else ["worker"]
        if state["backlog"]:
            degraded.append("relay")
        try:
            await asyncio.wait_for(cache().ping(), 0.6)
        except (RedisError, OSError, TimeoutError):
            degraded.append("redis")
        return {"status": "ready", "degraded": degraded}

    @app.get("/metrics")
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


LUA = """
local t=redis.call('TIME')
local now=t[1]+t[2]/1000000
local old=redis.call('HMGET',KEYS[1],'at','n')
local n=math.min(200,(tonumber(old[2]) or 200)+100*math.max(0,now-(tonumber(old[1]) or now)))
local ok=n>=1 and 1 or 0
redis.call('HSET',KEYS[1],'at',now,'n',n-ok)
redis.call('EXPIRE',KEYS[1],60)
return ok
"""


@lru_cache(4096)
def bucket(source):
    return [time.monotonic(), 50]


async def limit(source):
    try:
        ok = await asyncio.wait_for(cache().eval(LUA, 1, "rate:" + source), 0.6)
    except (RedisError, OSError, TimeoutError):
        b = bucket(source)
        now = time.monotonic()
        n = min(50, b[1] + 25 * (now - b[0]))
        ok = n >= 1
        b[:] = now, n - int(ok)
    if not ok:
        raise HTTPException(429, "Source rate exceeded", headers={"Retry-After": "1"})

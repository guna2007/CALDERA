"""Open-loop synthetic ingress. The reconciliation query runs on the private network."""

import asyncio
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from uuid import uuid4

import httpx

SQL = """SELECT a.id, i.status FROM alerts a LEFT JOIN memberships m ON m.alert_id=a.id
LEFT JOIN incidents i ON i.id=m.incident_id WHERE a.environment=:env"""


async def durable(env):
    from caldera.shared.db import factory, run

    if os.getenv("CALDERA_MODE", "offline") != "offline":
        raise RuntimeError("Load tests require offline mode")
    async with factory()() as s:
        return dict((await run(s, SQL, env=env)).all())


async def reconcile(env):
    if os.getenv("CALDERA_CONTAINER"):
        return await durable(env)
    data = await asyncio.to_thread(
        subprocess.check_output,
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "gateway",
            "python",
            "-m",
            "caldera.feedback.load",
            env,
        ],
    )
    return json.loads(data)


async def phase(client, hz, seconds):
    env = "load-" + uuid4().hex
    await reconcile(env)
    latencies = []
    counts = Counter()
    accepted = set()

    async def post(n):
        body = {
            "source": "load",
            "environment": env,
            "service": "orders" + str(n // 100),
            "severity": "error",
            "message": "Connection pool exhausted SQLSTATE 53300",
            "external_id": str(n),
            "occurred_at": datetime.now(UTC).isoformat(),
        }
        at = time.perf_counter()
        try:
            response = await client.post("/v1/alerts", json=body)
        except httpx.HTTPError:
            counts["transport"] += 1
            return
        counts[str(response.status_code)] += 1
        if response.status_code == 202:
            latencies.append(1000 * (time.perf_counter() - at))
            accepted.add(response.json()["alert_id"])

    start = time.perf_counter()
    async with asyncio.TaskGroup() as group:
        for n in range(hz * seconds):
            await asyncio.sleep(max(0, start + n / hz - time.perf_counter()))
            group.create_task(post(n))
    end = time.perf_counter()
    while True:
        records = await reconcile(env)
        statuses = Counter(records.get(i) for i in accepted)
        unfinished = len(accepted) - statuses["completed"] - statuses["failed"]
        if not unfinished or time.perf_counter() - end > 300:
            break
        await asyncio.sleep(2)
    return {
        "environment": env,
        "target_per_second": hz,
        "duration_s": seconds,
        "elapsed_s": end - start,
        "responses": dict(counts),
        "unique_accepted": len(accepted),
        "accepted_per_min": len(accepted) * 60 / (end - start),
        "p95_ms": statistics.quantiles(latencies, n=100, method="inclusive")[94]
        if len(latencies) > 1
        else None,
        "missing": len(accepted - records.keys()),
        "dlq": statuses["failed"],
        "unfinished": unfinished - len(accepted - records.keys()),
        "unassigned": sum(i in records and records[i] is None for i in accepted),
        "duplicate_acceptances": counts["202"] - len(accepted),
        "completed": statuses["completed"],
        "drain_s": time.perf_counter() - end,
    }


async def load():
    from caldera.cli import config

    env = config()
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8000",
        trust_env=False,
        headers={"Authorization": "Bearer " + env["INGEST_TOKEN"]},
        timeout=10,
    ) as c:
        return {
            "mode": "offline",
            "python": platform.python_version(),
            "cpu": platform.processor(),
            "cores": os.cpu_count(),
            "httpx": httpx.__version__,
            "seed": "sequential",
            "warmup": await phase(c, 20, 60),
            "steady": await phase(c, 20, 600),
            "burst": await phase(c, 100, 60),
        }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(durable(sys.argv[1]))))

"""Pipe to the gateway container. Use isolated, offline infrastructure."""

import asyncio
import json
import os
import platform
from time import monotonic

from caldera.feedback.evaluation import SEED, compression, stack_inputs
from caldera.gateway.main import persist
from caldera.shared.contracts import Alert
from caldera.shared.db import factory, one, uid


async def measure():
    if os.getenv("CALDERA_MODE", "offline") != "offline":
        raise ValueError("Use the offline stack")
    env = "batch-" + uid()
    rows = stack_inputs()
    result = compression(rows)
    start = monotonic()
    for offset in range(0, len(rows), 100):
        async with factory().begin() as s:
            for event in rows[offset : offset + 100]:
                fields = dict(event, environment=env, severity="critical")
                fields["external_id"] = fields.pop("id")
                await persist(s, Alert(**fields))
    while True:
        async with factory()() as s:
            counts = await one(
                s,
                """SELECT count(*) AS durable,count(m.incident_id) AS assigned,
                count(distinct m.incident_id) AS incidents,
                count(*) filter(where i.status='completed') AS completed,
                count(*) filter(where i.status='failed') AS failed
                FROM alerts a LEFT JOIN memberships m ON a.id=m.alert_id
                LEFT JOIN incidents i ON m.incident_id=i.id WHERE a.environment=:env""",
                env=env,
            )
        if counts.completed + counts.failed == len(rows) or monotonic() - start > 480:
            break
        await asyncio.sleep(3)
    result.update(dict(counts))
    result.update(
        seed=SEED,
        python=platform.python_version(),
        cores=os.cpu_count(),
        mode="simulated",
        persisted_incidents=counts.incidents,
        drained_seconds=monotonic() - start,
    )
    print(json.dumps(result))
    assert counts.durable == counts.completed == len(rows)
    assert counts.incidents == result["trace_groups"]


if __name__ == "__main__":
    asyncio.run(measure())

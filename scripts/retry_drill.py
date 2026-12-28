"""Run via stdin on the disposable CI gateway with the normal worker paused."""

import asyncio
from unittest.mock import AsyncMock, patch

from caldera.cli import replay
from caldera.gateway.main import persist
from caldera.shared.contracts import Alert
from caldera.shared.db import factory, one, uid
from caldera.worker.main import assign, process
from caldera.worker.signals import scenario


async def drill(error, attempts):
    async with factory().begin() as s:
        aid = await persist(s, Alert(**(scenario("pool")[0] | {"environment": uid()})))
        await assign(s, aid)
        jid = (
            await one(
                s,
                "SELECT id FROM jobs JOIN memberships USING(incident_id) WHERE alert_id=:a",
                a=aid,
            )
        ).id
    with patch("caldera.worker.main.investigate", AsyncMock(side_effect=error)):
        for n in range(1, attempts + 1):
            async with factory()() as s:
                delay = (
                    await one(
                        s,
                        "SELECT extract(epoch from (due-now())) AS delay FROM jobs WHERE id=:j",
                        j=jid,
                    )
                ).delay
            await asyncio.sleep(max(float(delay), 0) + 0.1)
            await process(jid)
            async with factory()() as s:
                job = await one(s, "SELECT attempts,status FROM jobs WHERE id=:j", j=jid)
                assert job.attempts == n and job.status == ("failed" if n == attempts else "queued")
    for _ in range(50):
        async with factory()() as s:
            if await one(
                s,
                "SELECT id FROM outbox WHERE kind='failed' AND ref=:j AND sent IS NOT NULL",
                j=jid,
            ):
                break
        await asyncio.sleep(0.2)
    else:
        raise AssertionError("Missing confirmed DLQ event")
    assert (await replay(jid, "ci-operator"))["replayed"]
    await process(jid)
    assert not (await replay(jid, "ci-operator"))["replayed"]
    async with factory()() as s:
        assert await one(
            s, "SELECT 1 FROM audit JOIN revisions USING(job_id) WHERE job_id=:j", j=jid
        )


async def main():
    await drill(TimeoutError(), 3)
    await drill(ValueError(), 1)
    print("Delayed retry, permanent failure, confirmed DLQ delivery and audited replay passed")


if __name__ == "__main__":
    asyncio.run(main())

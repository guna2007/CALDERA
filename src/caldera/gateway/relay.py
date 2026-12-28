import asyncio
import json
import os

from caldera.shared.db import factory, run


async def connect():
    import aio_pika

    connection = await aio_pika.connect_robust(os.environ["AMQP_URL"], timeout=5)
    channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
    await channel.declare_queue("caldera.failed", durable=True)
    queue = await channel.declare_queue("caldera", durable=True)
    return connection, channel, queue


async def publish(channel):
    import aio_pika

    async with factory().begin() as s:
        rows = (
            (
                await run(
                    s,
                    """SELECT * FROM outbox WHERE sent IS NULL AND due<=now()
            ORDER BY due,id LIMIT 50 FOR UPDATE SKIP LOCKED""",
                )
            )
            .mappings()
            .all()
        )
        for row in rows:
            message = aio_pika.Message(
                row.ref.encode(),
                type=row.kind,
                headers=row.context,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            )
            ack = await channel.default_exchange.publish(
                message,
                routing_key="caldera.failed" if row.kind == "failed" else "caldera",
                mandatory=True,
                timeout=5,
            )
            if not ack:
                raise RuntimeError("Missing broker confirmation")
            await run(s, "UPDATE outbox SET sent=now() WHERE id=:i", i=row.id)
        return len(rows)


async def relay():
    while True:
        try:
            connection, channel, _ = await connect()
            async with connection:
                while True:
                    if not await publish(channel):
                        await asyncio.sleep(0.1)
        except Exception as exc:  # noqa: BLE001 - isolate each durable task and report its error type
            print(json.dumps({"event": "relay_unavailable", "error": type(exc).__name__}))
            await asyncio.sleep(2)

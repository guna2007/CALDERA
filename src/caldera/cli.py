import argparse
import asyncio
import json
import os
import secrets
from pathlib import Path


def setup():
    path = Path(".env")
    lines = path.read_text().splitlines() if path.exists() else []
    keys = ("INGEST_TOKEN", "READ_TOKEN", "REVIEW_TOKEN", "POSTGRES_PASSWORD", "RABBITMQ_PASSWORD")
    for key in keys:
        indexes = [n for n, line in enumerate(lines) if line.partition("=")[0].strip() == key]
        if not indexes:
            lines.append(key + "=" + secrets.token_hex(32))
        elif not lines[indexes[-1]].partition("=")[2].strip():
            lines[indexes[-1]] = key + "=" + secrets.token_hex(32)
    content = "\n".join(lines) + "\n"
    if not path.exists() or path.read_text() != content:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(content)
    print("Local configuration ready")


async def replay(job_id, actor):
    from caldera.shared.contracts import scrub
    from caldera.shared.db import enqueue, factory, one, run

    if not actor.strip() or len(actor) > 128 or scrub(actor) != actor or "\x00" in actor:
        raise ValueError("Supply a non-sensitive operator identifier")
    async with factory().begin() as s:
        job = await one(s, "SELECT * FROM jobs WHERE id=:j FOR UPDATE", j=job_id)
        if not job or job.status != "failed":
            return {"replayed": False}
        await run(s, "INSERT INTO audit(job_id,actor) VALUES(:j,:a)", j=job_id, a=actor)
        await run(s, "UPDATE jobs SET status='queued',attempts=0,due=now() WHERE id=:j", j=job_id)
        await run(
            s,
            """UPDATE incidents SET status='queued' WHERE id=:iid
                        AND revision=:rev AND status='failed'""",
            iid=job.incident_id,
            rev=job.revision,
        )
        await enqueue(s, "job", job_id)
        return {"replayed": True}


def config():
    env = dict(os.environ)
    if Path(".env").exists():
        for line in Path(".env").read_text().splitlines():
            k, _, v = line.partition("=")
            env.setdefault(k, v)
    return env


async def demo(name, *, include_run=False):
    import httpx

    env = config()
    base = "http://127.0.0.1:8000"

    def auth(key):
        return {"Authorization": "Bearer " + env[key + "_TOKEN"]}

    async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=10) as c:
        r = await c.post("/v1/demo-runs", json={"scenario_id": name}, headers=auth("REVIEW"))
        rid = r.raise_for_status().json()["run_id"]
        async with asyncio.timeout(180):
            while True:
                await asyncio.sleep(0.5)
                record = (
                    (await c.get("/v1/demo-runs/" + rid, headers=auth("READ")))
                    .raise_for_status()
                    .json()
                )
                if record["status"] == "failed":
                    raise SystemExit("Demo failed")
                if record["incident_id"]:
                    d = (
                        (
                            await c.get(
                                "/v1/incidents/" + record["incident_id"], headers=auth("READ")
                            )
                        )
                        .raise_for_status()
                        .json()
                    )
                    if name == "cascade" and d["result"]["outcome"] != "diagnosed":
                        raise SystemExit("Cascade not diagnosed")
                    return (rid, d) if include_run else d


def main():
    parser = argparse.ArgumentParser()
    p = parser.add_subparsers(dest="cmd", required=True)
    for name in ["setup", "export-replay", "eval", "load"]:
        p.add_parser(name)
    p.add_parser("demo").add_argument(
        "--scenario",
        default="cascade",
        choices=["pool", "cascade", "deploy", "ambiguous", "cache", "outage"],
    )
    rp = p.add_parser("replay")
    rp.add_argument("--job-id", required=True)
    rp.add_argument("--actor", required=True)
    args = parser.parse_args()
    if args.cmd == "setup":
        return setup()
    if args.cmd == "export-replay":
        if not os.getenv("CALDERA_CONTAINER"):
            import subprocess

            raise SystemExit(
                subprocess.call(
                    ["docker", "compose", "exec", "-T", "gateway", "caldera", "export-replay"]
                )
            )
        from caldera.feedback.export import export

        print(asyncio.run(export()))
        return
    if args.cmd == "eval":
        from caldera.feedback.evaluation import evaluate

        action = evaluate()
    elif args.cmd == "demo":
        action = demo(args.scenario)
    elif args.cmd == "load":
        from caldera.feedback.load import load

        action = load()
    elif not os.getenv("CALDERA_CONTAINER"):
        import subprocess

        raise SystemExit(
            subprocess.call(
                [
                    "docker",
                    "compose",
                    "exec",
                    "-T",
                    "gateway",
                    "caldera",
                    "replay",
                    "--job-id",
                    args.job_id,
                    "--actor",
                    args.actor,
                ]
            )
        )
    else:
        action = replay(args.job_id, args.actor)
    print(json.dumps(asyncio.run(action), indent=2))


if __name__ == "__main__":
    main()

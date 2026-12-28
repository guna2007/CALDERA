"""Destructive process tests restricted to a disposable offline CI stack."""

import os
import re
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx

from caldera.cli import config
from caldera.worker.signals import scenario

COMPOSE = ["docker", "compose"]


def compose(*args):
    subprocess.run([*COMPOSE, *args], check=True, timeout=90)


def query(sql):
    return subprocess.check_output(
        [*COMPOSE, "exec", "-T", "db", "psql", "-U", "caldera", "-d", "caldera", "-Atc", sql],
        text=True,
        timeout=10,
    ).strip()


def eventually(check, seconds=100):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        result = check()
        if result:
            return result
        time.sleep(1)
    raise TimeoutError("Recovery deadline exceeded")


def main():
    project = os.getenv("COMPOSE_PROJECT_NAME", "")
    ci = re.fullmatch(r"ci[0-9]+", project) and os.getenv("GITHUB_ACTIONS") == "true"
    local = (
        re.fullmatch(r"caldera-audit[0-9]+", project)
        and os.getenv("CALDERA_DISPOSABLE_PROJECT") == project
    )
    if not (ci or local):
        raise SystemExit("Requires an explicitly disposable isolated project")
    for service in ("gateway", "worker"):
        subprocess.run(
            [
                *COMPOSE,
                "exec",
                "-T",
                service,
                "python",
                "-c",
                "import os; assert os.environ['CALDERA_MODE'] == 'offline'",
            ],
            check=True,
        )
    if (
        subprocess.check_output([*COMPOSE, "port", "gateway", "8000"], text=True).strip()
        != "127.0.0.1:8000"
    ):
        raise SystemExit("Unexpected gateway binding")
    env = config()
    client = httpx.Client(base_url="http://127.0.0.1:8000/v1/", trust_env=False)

    def send(a):
        response = client.post(
            "alerts", json=a, headers={"Authorization": "Bearer " + env["INGEST_TOKEN"]}
        )
        return response.raise_for_status().json()["alert_id"]

    def get(path):
        return (
            client.get(path, headers={"Authorization": "Bearer " + env["READ_TOKEN"]})
            .raise_for_status()
            .json()
        )

    def done(i):
        return get("incidents/" + i)["status"] == "completed"

    namespace = uuid4().hex
    events = [a | {"environment": namespace} for a in scenario("pool")]
    compose("stop", "rabbitmq", "redis")
    try:
        aid = send(events[0])
        assert send(events[0]) == aid and not get("alerts/" + aid)["incident_id"]
        assert query(f"SELECT count(*) FROM outbox WHERE ref='{aid}' AND sent IS NULL") == "1"
    finally:
        compose("start", "rabbitmq", "redis")
    iid = eventually(lambda: get("alerts/" + aid)["incident_id"])
    eventually(lambda: done(iid))
    assert get("incidents/" + iid)["result"]["outcome"] == "inconclusive"
    # Hold result persistence open until the worker owns a durable lease.
    with subprocess.Popen(
        [
            *COMPOSE,
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            "caldera",
            "-d",
            "caldera",
            "-c",
            "BEGIN; LOCK TABLE revisions IN SHARE MODE; SELECT pg_sleep(35); COMMIT;",
        ],
        stdout=subprocess.DEVNULL,
    ) as lock:
        eventually(
            lambda: (
                query(
                    "SELECT count(*) FROM pg_locks WHERE relation='revisions'::regclass AND mode='ShareLock' AND granted"
                )
                == "1"
            ),
            10,
        )
        send(events[1])
        eventually(lambda: get("incidents/" + iid)["status"] == "investigating", 20)
        compose("kill", "-s", "SIGKILL", "worker")
        compose("start", "worker")
        lock.wait(timeout=45)
    eventually(lambda: done(iid), 110)
    record = get("incidents/" + iid)
    assert record["revision"] == 2 and len(record["history"]) == 1
    assert record["result"]["root_cause"] == "orders: connection pool exhaustion"
    assert (
        query(f"SELECT count(*) FROM jobs JOIN revisions ON job_id=id WHERE incident_id='{iid}'")
        == "2"
    )
    assert int(query(f"SELECT attempts FROM jobs WHERE incident_id='{iid}' AND revision=2")) >= 2
    compose("stop", "worker")
    try:
        with Path("scripts/retry_drill.py").open("rb") as source:
            subprocess.run(
                [*COMPOSE, "exec", "-T", "gateway", "python", "-"],
                stdin=source,
                check=True,
                timeout=70,
            )
    finally:
        compose("start", "worker")
    print("Broker and Redis downtime, late evidence, worker death and lease recovery passed")


if __name__ == "__main__":
    main()

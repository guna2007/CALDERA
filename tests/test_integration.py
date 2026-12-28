"""Run against an isolated Compose project after readiness."""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest

from caldera.cli import config
from caldera.worker.signals import scenario

pytestmark = pytest.mark.skipif(
    os.getenv("CALDERA_INTEGRATION") != "1", reason="Requires Compose services"
)


def auth(scope):
    return {"Authorization": "Bearer " + config()[scope + "_TOKEN"]}


def test_delivery():
    env = uuid4().hex
    rows = [a | {"environment": env} for a in scenario("cascade")]
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False) as c:

        def post(a):
            r = c.post("/v1/alerts", json=a, headers=auth("INGEST"))
            assert r.status_code == 202
            return r.json()["alert_id"]

        first = rows[0] | {"external_id": "sample"}
        with ThreadPoolExecutor(8) as pool:
            ids = set(pool.map(post, [first] * 16))
        assert len(ids) == 1
        assert (
            c.post(
                "/v1/alerts", json=first | {"message": "different"}, headers=auth("INGEST")
            ).status_code
            == 409
        )
        ids.update(post(a) for a in rows[1:])
        other = post(rows[0] | {"trace_id": "other", "service": "mail", "message": "Out of memory"})

        def get(path):
            return c.get("/v1/" + path, headers=auth("READ")).raise_for_status().json()

        for _ in range(90):
            incidents = {get("alerts/" + i)["incident_id"] for i in ids}
            if len(incidents) == 1 and None not in incidents:
                iid = next(iter(incidents))
                d = get("incidents/" + iid)
                if d["result"] and get("alerts/" + other)["incident_id"]:
                    break
            time.sleep(0.5)
        else:
            pytest.fail("No correlated investigation")
        assert get("alerts/" + other)["incident_id"] != iid
        assert d["result"]["root_cause"] == "auth: connection pool exhaustion"
        url = "http://127.0.0.1:8001/v1/incidents/" + iid + "/feedback"
        rating = {"revision": d["revision"], "rating": "helpful"}

        def review(data):
            return c.post(url, headers=auth("REVIEW"), json=data)

        assert review(rating | {"revision": 99}).status_code == 409
        assert review(rating).raise_for_status().json() == review(rating).raise_for_status().json()
        verified = rating | {
            "verified": True,
            "corrected_cause": d["result"]["root_cause"],
            "resolution": "Verified connection limit",
            "evidence_ids": d["result"]["evidence_ids"],
            "resolve": True,
        }
        assert review(verified | {"supersede": "no-such-document"}).status_code == 422
        saved = review(verified)
        assert saved.status_code == 200
        assert review(verified).json() == saved.json()
        assert review(verified | {"resolution": "Conflicting record"}).status_code == 409
        assert get("incidents/" + iid)["status"] == "resolved"

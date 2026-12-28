import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from caldera.cli import setup
from caldera.feedback.export import Recording
from caldera.gateway.main import app
from caldera.shared.contracts import Alert, Review
from caldera.worker.signals import scenario


def test_configuration(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    setup()
    env = tmp_path / ".env"
    first = env.read_bytes()
    setup()
    assert env.read_bytes() == first
    assert len({line.split(b"=")[1] for line in first.splitlines()}) == 5


def test_validation(monkeypatch):
    monkeypatch.setenv("INGEST_TOKEN", "local-test")
    client = TestClient(app)
    assert client.post("/v1/alerts").status_code == 401
    client.headers["Authorization"] = "Bearer local-test"
    assert client.get("/v1/incidents").status_code == 401
    assert client.post("/v1/alerts", content=b"x" * 262145).status_code == 413
    for bad in (
        {"source": 1},
        {"occurred_at": 123},
        {"occurred_at": "2026-12-01"},
        {"unknown": True},
        {"message": "bad\x00event"},
    ):
        assert client.post("/v1/alerts", json=scenario("pool")[0] | bad).status_code == 422
    with pytest.raises(ValidationError):
        Review(revision=1, rating="helpful", verified=True)


def test_scrub_and_identity():
    a = scenario("pool")[0]
    a.update(
        message="user=canary email=canary@example.com 192.168.1.1 password=canary",
        stack_trace="Authorization: Bearer canary\nclient_secret=canary refresh_token=canary\n"
        "eyJcanary.abcd.efgh\n-----BEGIN PRIVATE KEY-----\ncanary\n-----END PRIVATE KEY-----",
    )
    first = Alert(**a)
    assert "canary" not in json.dumps(first.clean())
    assert "192.168" not in json.dumps(first.clean())
    assert first.keys() == Alert(**a).keys()
    assert first.keys() != Alert(**(a | {"occurred_at": "2026-01-01T00:00:00Z"})).keys()
    left = Alert(**a, external_id="e")
    right = Alert(**(a | {"message": "other"}), external_id="e")
    assert left.keys()[0] == right.keys()[0] and left.keys()[1] != right.keys()[1]


def test_export_constraints():
    records = json.loads(Path("dashboard/src/replays.json").read_text(encoding="utf8"))
    obj = next(
        Recording.model_validate(r).model_dump() for r in records if r["scenario_id"] == "cache"
    )
    assert obj["incident"]["result"]["cache_status"] == "hit"
    for key, bad in (
        ("evidence_ids", ["unknown"]),
        ("prior_incident_id", None),
        ("prior_incident_id", obj["incident"]["id"]),
        ("evidence_score", 2),
        ("evidence_ids", []),
        ("limitations", ["client_secret=canary"]),
        ("limitations", ["/var/lib/data"]),
        ("limitations", ["Bearer canary"]),
        ("headers", {}),
    ):
        copy = json.loads(json.dumps(obj))
        copy["incident"]["result"][key] = bad
        with pytest.raises(ValidationError):
            Recording.model_validate(copy)

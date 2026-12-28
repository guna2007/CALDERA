"""Public recordings are built only from locally executed synthetic cases."""

import json
import os
import re
from datetime import datetime
from typing import Literal, get_args

from pydantic import Field, model_validator

from caldera.cli import demo
from caldera.shared.contracts import Scenarios, Strict
from caldera.shared.db import factory, one, snapshot
from caldera.worker.engine import Result
from caldera.worker.signals import allowed, assess, scenario

unsafe = re.compile(
    r"authorization|cookie\s*[:=]|client[_-]?secret|refresh[_-]?token|private key|(?:gh[pousr]_|AKIA)[\w-]{8,}|(?:password|token|secret|api[_-]?key)[\\\x22\x27]*\s*[:=]|/(?:var|opt|root|app|mnt|srv|usr|private)/|bearer\s+|https?://|[a-z]:[\\/]|/(?:users|home|tmp|etc)/|\S+@\S+\.\S+|ghp_|sk-[a-z0-9]{12}",
    re.IGNORECASE,
)


class Event(Strict):
    offset_ms: int = Field(ge=0)
    label: str


class Incident(Strict):
    id: str
    severity: str
    services: list[str]
    created_at: str
    status: Literal["completed"]
    revision: Literal[1]
    result: Result
    history: list[Result] = Field(max_length=0)


class Recording(Strict):
    version: Literal[1]
    scenario_id: Scenarios
    run_id: str = Field(min_length=1)
    mode: Literal["simulated"]
    events: list[Event] = Field(min_length=1)
    incident: Incident

    @model_validator(mode="after")
    def validate_capture(self):
        r = self.incident.result
        if (
            not r.simulated
            or r.incident_id != self.incident.id
            or r.revision != 1
            or unsafe.search(self.model_dump_json())
        ):
            raise ValueError("Unsafe recording or missing provenance")
        if not set(r.evidence_ids) <= {e.id for e in r.evidence} or not set(r.runbook_ids) <= {
            p.id for p in r.passages
        }:
            raise ValueError("Unverified citation")
        cause, points, refs, conflicts = assess(r.evidence)
        if points != r.breakdown.model_dump() or sum(points.values()) != r.evidence_score:
            raise ValueError("Inconsistent evidence score")
        if r.outcome == "diagnosed":
            if (
                not cause
                or r.root_cause != cause
                or r.contradictions
                or not allowed(points, conflicts, bool(refs) and set(refs) <= set(r.evidence_ids))
            ):
                raise ValueError("Unsupported diagnosis")
        elif r.root_cause is not None:
            raise ValueError("Cause requires diagnosis")
        if r.cache_status == "hit" and (
            not r.prior_incident_id
            or r.prior_incident_id == r.incident_id
            or self.scenario_id != "cache"
            or r.model_route != "verified-reuse"
        ):
            raise ValueError("Missing verified prior")
        if any(a.offset_ms > b.offset_ms for a, b in zip(self.events, self.events[1:])):
            raise ValueError("Invalid event order")
        return self


def recording(name, rid, incident, rows, finished):
    # Restrict replay to the exact synthetic event stream created by this run.
    expected = scenario(name)
    for row, spec in zip(rows, expected, strict=True):
        if row["environment"] != "demo-" + rid or any(
            row.get(k) != spec[k] for k in ("service", "message", "source", "deployment_id")
        ):
            raise ValueError("Unexpected demo data")
    start = datetime.fromisoformat(rows[0]["occurred_at"])
    events = [
        Event(
            offset_ms=round(
                (datetime.fromisoformat(a["occurred_at"]) - start).total_seconds() * 1000
            ),
            label=a["service"] + " · " + a["message"],
        )
        for a in rows
    ]
    events.append(
        Event(
            offset_ms=round((finished - start).total_seconds() * 1000),
            label="Investigation completed",
        )
    )
    return Recording(
        version=1, scenario_id=name, run_id=rid, mode="simulated", events=events, incident=incident
    )


async def capture(name):
    rid, incident = await demo(name, include_run=True)
    iid = incident["id"]
    async with factory()() as session:
        rows = await snapshot(session, iid, 1)
        result = incident["result"]
        completed = await one(
            session,
            """
            SELECT v.finished FROM runs r JOIN jobs j USING(incident_id)
            JOIN revisions v ON j.id=v.job_id WHERE r.id=:rid AND r.scenario=:name
            AND r.status='completed' AND j.incident_id=:iid AND j.revision=1
            """,
            rid=rid,
            name=name,
            iid=iid,
        )
        if name == "cache":
            prior = await one(
                session,
                """
                SELECT 1 FROM knowledge WHERE incident_id=:prior AND active
                AND environment=:env AND cause=:cause AND provenance->>'reviewer'='synthetic-reviewer'
                """,
                prior=result["prior_incident_id"],
                env="demo-" + rid,
                cause=result["root_cause"],
            )
            if result["cache_status"] != "hit" or not prior:
                raise ValueError("Missing verified seed")
        return recording(name, rid, incident, rows, completed.finished)


async def export():
    if os.getenv("CALDERA_MODE", "offline") != "offline":
        raise ValueError("Public export requires offline mode")
    return json.dumps(
        [(await capture(name)).model_dump() for name in get_args(Scenarios)],
        indent=2,
        allow_nan=False,
    )

"""Public recordings are built only from locally executed synthetic cases."""

import json
import os
import re
from datetime import UTC, datetime
from typing import Literal, get_args
from uuid import uuid4

from pydantic import Field, model_validator

from caldera.shared.contracts import Scenarios, Strict
from caldera.worker.engine import MemoryStore, Result, investigate, scenario, verify

unsafe = re.compile(
    r"authorization\s*:|bearer\s+|(?:password|token|secret|api[_-]?key)\s*[:=]|https?://|[a-z]:[\\/]|/(?:users|home|tmp|etc)/|\S+@\S+\.\S+|ghp_|sk-[a-z0-9]{12}",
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
        if r.cache_status == "hit" and not r.prior_incident_id:
            raise ValueError("Missing verified prior")
        if any(a.offset_ms > b.offset_ms for a, b in zip(self.events, self.events[1:])):
            raise ValueError("Invalid event order")
        return self


def new_id():
    return uuid4().hex


async def capture(name):
    store = MemoryStore()
    if name == "cache":
        prior = [dict(a, id=new_id()) for a in scenario("pool")]
        previous = await investigate(new_id(), 1, prior, session=store)
        if previous["root_cause"] != "orders: connection pool exhaustion":
            raise ValueError("Unexpected seed cause")
        await verify(
            store,
            prior,
            previous,
            {
                "verified": True,
                "reviewer": "synthetic-reviewer",
                "corrected_cause": previous["root_cause"],
                "resolution": "Confirmed pool utilization and released idle sessions.",
                "evidence_ids": previous["evidence_ids"],
            },
        )
    rows = [dict(a, id=new_id()) for a in scenario(name)]
    iid = new_id()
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
    result = await investigate(iid, 1, rows, session=store, outage=name == "outage")
    if name == "cache" and (
        result["cache_status"] != "hit" or result["prior_incident_id"] != previous["incident_id"]
    ):
        raise ValueError("Verified reuse unavailable")
    events.append(
        Event(
            offset_ms=events[-1].offset_ms + result["latency_ms"], label="Investigation completed"
        )
    )
    return Recording(
        version=1,
        scenario_id=name,
        run_id=new_id(),
        mode="simulated",
        events=events,
        incident=Incident(
            id=iid,
            severity=rows[0]["severity"],
            services=result["affected_services"],
            created_at=datetime.now(UTC).isoformat(),
            status="completed",
            revision=1,
            result=result,
            history=[],
        ),
    )


async def export():
    if os.getenv("CALDERA_MODE", "offline") != "offline":
        raise ValueError("Public export requires offline mode")
    return json.dumps(
        [(await capture(name)).model_dump() for name in get_args(Scenarios)],
        indent=2,
        allow_nan=False,
    )

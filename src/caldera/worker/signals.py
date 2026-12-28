"""Synthetic fault taxonomy and conservative, independent evidence scoring."""

import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from math import fsum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

FAMILIES = {
    "connection pool exhaustion": (
        "connection pool exhausted",
        "pool utilization 100%",
        "Compare active connections with the pool limit and inspect waiting queries.",
    ),
    "memory limit exceeded": (
        "out of memory",
        "oom kills increased",
        "Inspect the container memory ceiling and kernel eviction events.",
    ),
    "dependency timeout": (
        "upstream deadline exceeded",
        "upstream latency over budget",
        "Compare the upstream latency distribution with the configured deadline.",
    ),
    "deployment regression": (
        "incompatible schema",
        "error rate rose after rollout",
        "Compare failing traces across release cohorts and inspect the migration diff.",
    ),
    "disk saturation": (
        "no space left on device",
        "disk utilization 100%",
        "Inspect free bytes and inode availability on the affected mount.",
    ),
}
VOLATILE = re.compile(
    r"\b(?:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|[0-9a-f]{16,64}"
    r"|\d{4}-\d\d-\d\dT\S+|(?:request|trace|span|pid|user|order|session)(?:_id)?[=:]\S+"
    r"|\d+(?:\.\d+)?(?:ms|sec|s))\b",
    re.IGNORECASE,
)
CODES = re.compile(r"\b(?:[A-Z_]*\d{3,6}|E[A-Z_]{3,})\b")


def template(message: str) -> str:
    return " ".join(VOLATILE.sub("<var>", message).split())


def matches(message, signal):
    text = message.casefold()
    return text.startswith(signal) and (
        len(text) == len(signal) or text[len(signal)] in " \t\n,.:;(["
    )


def family(message):
    return next((f for f, (signal, _, _) in FAMILIES.items() if matches(message, signal)), None)


def timestamp(a):
    return datetime.fromisoformat(a["occurred_at"])


def ordered(alerts):
    events = sorted(alerts, key=lambda a: (timestamp(a), a["id"]))
    if not events or len({a["environment"] for a in events}) != 1:
        raise ValueError("Expected one nonempty incident environment")
    if timestamp(events[-1]) - timestamp(events[0]) > timedelta(minutes=5):
        raise ValueError("Event outside incident window")
    return events


def event_template(a):
    message = a["message"]
    if a.get("stack_trace"):
        message += "\n" + a["stack_trace"]
    return template(message)


def cluster(events, embed=None):
    groups = defaultdict(list)
    for a in events:
        groups[a["service"], event_template(a)].append(a)
    vectors = {}
    if embed:
        unique = list(dict.fromkeys(t for _, t in groups))
        vectors = dict(zip(unique, embed(unique), strict=True))
    merged = {}
    for (svc, t), rows in groups.items():
        target = t
        if vectors:
            for s, rep in merged:
                if (
                    s == svc
                    and family(t) == family(rep)
                    and CODES.findall(t) == CODES.findall(rep)
                    and fsum(x * y for x, y in zip(vectors[t], vectors[rep], strict=True)) >= 0.88
                ):
                    target = rep
                    break
        merged.setdefault((svc, target), []).extend(rows)
    result = []
    for (svc, t), rows in merged.items():
        rows.sort(key=lambda a: (timestamp(a), a["id"]))
        result.append(
            {
                "service": svc,
                "template": t[:256],
                "count": len(rows),
                "first": rows[0]["occurred_at"],
                "last": rows[-1]["occurred_at"],
                "example_ids": [a["id"] for a in rows[:3]],
            }
        )
    return result


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(Strict):
    id: str
    service: str
    occurred_at: str
    message: str
    tool: Literal[
        "fetch_recent_git_commits",
        "check_service_health",
        "query_trace_dependencies",
        "fetch_related_logs",
    ]


def tool_name(a):
    return {
        "metrics": "check_service_health",
        "git": "fetch_recent_git_commits",
        "traces": "query_trace_dependencies",
    }.get(a["source"], "fetch_related_logs")


def observations(events, tool):
    """Filter the already-scoped synthetic snapshot. No user-selected external target."""
    for a in events:
        if tool_name(a) == tool:
            yield Evidence(
                id=a["id"],
                service=a["service"],
                occurred_at=a["occurred_at"],
                message=a["message"][:256],
                tool=tool,
            )


def fetch_recent_git_commits(events):
    return list(observations(events, "fetch_recent_git_commits"))


def check_service_health(events):
    return list(observations(events, "check_service_health"))


def query_trace_dependencies(events):
    return list(observations(events, "query_trace_dependencies"))


def fetch_related_logs(events):
    return list(observations(events, "fetch_related_logs"))


def rubric(direct, confirmation, ordering, origin):
    return {
        "direct": 40 if direct else 0,
        "corroboration": 25 if confirmation else 0,
        "ordering": 20 if ordering else 0,
        "origin": 15 if origin else 0,
    }


def allowed(points, contradictions, references_valid):
    return bool(
        points["direct"]
        and points["corroboration"]
        and sum(points.values()) >= 75
        and references_valid
        and not contradictions
    )


def assess(evidence):
    faults = {}
    for e in evidence:
        if e.tool == "fetch_related_logs" and (f := family(e.message)):
            faults.setdefault((e.service, f), e)
    contradictions = []
    if not faults:
        return None, rubric(False, False, False, False), [], contradictions
    (svc, f), direct = next(iter(faults.items()))
    if len(faults) > 1:
        contradictions.append("Competing direct faults require independent isolation.")
    health = [e for e in evidence if e.service == svc and e.tool == "check_service_health"]
    if any(e.message.casefold().startswith("healthy") for e in health):
        contradictions.append("Service health conflicts with the reported fault.")
    confirmation = next((e for e in health if matches(e.message, FAMILIES[f][1])), None)
    others = [e for e in evidence if e.service != svc]
    paths = [
        e
        for e in others
        if e.tool == "query_trace_dependencies" and e.message == f"Timeout waiting for {svc}"
    ]
    origin = {e.service for e in others} == {e.service for e in paths}
    ordering = all(
        datetime.fromisoformat(e.occurred_at) >= datetime.fromisoformat(direct.occurred_at)
        for e in others + ([confirmation] if confirmation else [])
    )
    if not ordering:
        contradictions.append("Fault timestamp follows a symptom or corroborating signal.")
    if not origin:
        contradictions.append("A downstream service has no supporting dependency edge.")
    refs = [direct.id] + ([confirmation.id] if confirmation else []) + [e.id for e in paths]
    return f"{svc}: {f}", rubric(True, confirmation, ordering, origin), refs, contradictions


def scenario(name):
    """Actual input signals. No hidden labels or expected answers in events."""
    if name not in {"pool", "cache", "outage", "cascade", "deploy", "ambiguous"}:
        raise ValueError("Unknown scenario")
    now = datetime.now(UTC) - timedelta(seconds=8)
    trace = uuid4().hex
    svc = "auth" if name == "cascade" else "orders"
    rows = [
        ("synthetic", svc, "Connection pool exhausted SQLSTATE 53300"),
        ("metrics", svc, "Pool utilization 100% for 15s"),
    ]
    if name == "cascade":
        rows.extend(("traces", s, "Timeout waiting for auth") for s in ("orders", "payments"))
    if name == "deploy":
        rows = [
            ("git", svc, "Commit a0471bf changes customer schema"),
            ("synthetic", svc, "Incompatible schema on checkout"),
            ("metrics", svc, "Error rate rose after rollout"),
        ]
    if name == "ambiguous":
        rows = [
            ("synthetic", svc, "Intermittent HTTP 503"),
            ("synthetic", svc, "Intermittent HTTP 503"),
        ]
    return [
        {
            "source": source,
            "occurred_at": (now + timedelta(seconds=i)).isoformat(),
            "service": service,
            "message": message,
            "deployment_id": "release-42",
            "environment": "demo",
            "severity": "critical",
            "trace_id": trace,
        }
        for i, (source, service, message) in enumerate(rows)
    ]

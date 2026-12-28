"""Deterministic collection and gating around a bounded model proposal."""

import asyncio
import os
import re
from datetime import datetime
from time import monotonic
from typing import Literal

from . import knowledge, providers, signals
from .knowledge import MemoryStore, Passage, fetch_previous_incidents, search_runbooks, verify
from .signals import (
    FAMILIES,
    Evidence,
    Strict,
    allowed,
    assess,
    cluster,
    ordered,
    scenario,
    template,
)

__all__ = ["MemoryStore", "Result", "investigate", "scenario", "template", "verify"]


class Cluster(Strict):
    service: str
    template: str
    count: int
    first: str
    last: str
    example_ids: list[str]


class Breakdown(Strict):
    direct: int
    corroboration: int
    ordering: int
    origin: int


class Usage(Strict):
    input: int
    output: int


class Result(Strict):
    incident_id: str
    revision: int
    outcome: Literal["diagnosed", "inconclusive", "degraded"]
    root_cause: str | None
    evidence_score: int
    evidence_ids: list[str]
    contradictions: list[str]
    affected_services: list[str]
    suspect_commit: str | None
    alternatives: list[str]
    verification_steps: list[str]
    runbook_ids: list[str]
    model_route: str
    cache_status: Literal["hit", "miss", "bypass"]
    latency_ms: int
    token_usage: Usage | None
    estimated_cost: float | None
    clusters: list[Cluster]
    passages: list[Passage]
    breakdown: Breakdown
    evidence: list[Evidence]
    limitations: list[str]
    simulated: bool
    prior_incident_id: str | None


def collect(events):
    # Logs arrive in the snapshot. Deduplicate before invoking additional tools.
    unique = {}
    for a in events:
        key = (a["source"], a["service"], template(a["message"]))
        unique.setdefault(key, a)
    rows = list(unique.values())
    evidence = signals.fetch_related_logs(rows)
    sources = {a["source"] for a in rows}
    if "metrics" in sources:
        evidence.extend(signals.check_service_health(rows))
    # Reserve one slot for runbooks. Prefer trace edges over optional commit metadata.
    if "traces" in sources:
        evidence.extend(signals.query_trace_dependencies(rows))
    elif "git" in sources:
        evidence.extend(signals.fetch_recent_git_commits(rows))
    return sorted(evidence, key=lambda e: (datetime.fromisoformat(e.occurred_at), e.id))


async def investigate(incident_id, revision, alerts, *, session=None, redis=None, outage=False):
    start = monotonic()
    events = ordered(alerts)
    if session is None:
        session = MemoryStore()
    mode = os.getenv("CALDERA_MODE", "offline")
    services = sorted({a["service"] for a in events})
    collection_failed = False
    try:
        evidence = await asyncio.wait_for(asyncio.to_thread(collect, events), 2)
    except TimeoutError:
        evidence = []
        collection_failed = True
    candidate, points, required, contradictions = assess(evidence)
    deployments = {}
    for event in events:
        if event.get("deployment_id"):
            deployments.setdefault(event["service"], set()).add(event["deployment_id"])
    if any(len(values) > 1 for values in deployments.values()):
        contradictions.append("Signals span multiple deployments of the same service.")
    eligible = allowed(points, contradictions, bool(required))
    limitations = []
    groups = []
    passages = []
    previous = proposal = usage = vector = None
    route = "unavailable"
    # At most four tools, counting read-only snapshot queries.
    calls = 1 + int(any(a["source"] == "metrics" for a in events))
    calls += int(any(a["source"] in {"git", "traces"} for a in events))
    cacheable = calls <= 2 and eligible and knowledge.context(events)["dep"] and not outage
    try:
        # Leave time to validate and serialize before the worker's hard deadline.
        async with asyncio.timeout_at(
            asyncio.get_running_loop().time() + max(0, 58 - (monotonic() - start))
        ):
            if await asyncio.to_thread(knowledge.models):
                try:
                    groups = await asyncio.to_thread(cluster, events, knowledge.embed)
                    vector = (
                        await asyncio.to_thread(knowledge.embed, [knowledge.query_for(events)])
                    )[0]
                except (OSError, RuntimeError, ValueError, TypeError):
                    limitations.append("Embedding failed.")
            if vector is None:
                limitations.append("Templates and BM25 only. Semantic models unavailable.")
            if cacheable:
                try:
                    previous = await asyncio.wait_for(
                        fetch_previous_incidents(
                            session, redis, events, vector, candidate, incident_id, limitations
                        ),
                        2,
                    )
                except Exception:  # noqa: BLE001 - isolated optional datastore boundary
                    limitations.append("Verified history unavailable.")
            try:
                passages = await asyncio.wait_for(
                    search_runbooks(session, events, vector, limitations), 2
                )
            except Exception:  # noqa: BLE001 - a retrieval outage cannot erase primary evidence
                limitations.append("Runbook search unavailable.")
            if collection_failed:
                limitations.append("Evidence collection deadline reached.")
            elif previous:
                proposal = providers.Proposal(cause=previous[1], evidence_ids=required)
                route = "verified-reuse"
                if vector is None:
                    limitations.append("Exact verified signature reuse only.")
            else:
                proposal, route, usage = await providers.generate(
                    session,
                    mode,
                    len(services) > 1 or not eligible,
                    evidence,
                    passages,
                    candidate if eligible else None,
                    required,
                    outage,
                )
    except TimeoutError:
        limitations.append("Investigation deadline reached.")
    if not groups:
        groups = cluster(events)
    cause = proposal.cause if proposal and eligible and proposal.cause == candidate else None
    refs = proposal.evidence_ids if proposal else required
    if not proposal:
        limitations.append("Provider unavailable or returned invalid evidence.")
    elif not cause:
        limitations.append("Inconclusive - Needs Human Investigation")
        if not points["direct"]:
            limitations.append("No supported direct fault signal.")
        if not points["corroboration"]:
            limitations.append("Independent telemetry is missing.")
    commit = None
    if cause and cause.endswith(": deployment regression"):
        for e in evidence:
            if (
                e.tool == "fetch_recent_git_commits"
                and cause.startswith(e.service + ": ")
                and datetime.fromisoformat(e.occurred_at)
                <= next(
                    datetime.fromisoformat(item.occurred_at)
                    for item in evidence
                    if item.id == required[0]
                )
                and (match := re.match(r"Commit ([a-f0-9]{7,40})\b", e.message))
            ):
                commit = match[1]
                refs = list(dict.fromkeys([*refs, e.id]))
                break
    steps = ["Review the first failing trace and compare service health with its baseline."]
    if candidate:
        steps.insert(0, FAMILIES[candidate.rsplit(": ", 1)[1]][2])
    else:
        steps.insert(0, "Collect independent metrics and deployment times before assigning cause.")
    cost = None
    if usage and mode == "openai":
        cost = (usage["input"] * 150 + usage["output"] * 600) / 1e9
    return Result(
        incident_id=incident_id,
        revision=revision,
        root_cause=cause,
        evidence_score=sum(points.values()),
        evidence_ids=refs,
        contradictions=contradictions,
        affected_services=services,
        outcome="diagnosed" if cause else "inconclusive" if proposal else "degraded",
        suspect_commit=commit,
        alternatives=[candidate] if candidate and not cause else [],
        verification_steps=steps,
        runbook_ids=[p.id for p in passages],
        model_route=route,
        cache_status="hit" if previous else "miss" if cacheable else "bypass",
        latency_ms=round((monotonic() - start) * 1000),
        token_usage=usage,
        estimated_cost=cost,
        clusters=groups,
        passages=passages,
        breakdown=points,
        evidence=evidence,
        limitations=limitations,
        simulated=mode == "offline" or outage,
        prior_incident_id=previous[0] if previous else None,
    ).model_dump()

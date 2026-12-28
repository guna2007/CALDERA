import { test } from "node:test";
import assert from "node:assert/strict";
import { recording, recordings } from "../src/contracts.ts";
const timestamp = "2026-01-01T00:00:00Z";
function sample() {
  const result = {
    incident_id: "test",
    revision: 1,
    outcome: "inconclusive",
    root_cause: null,
    evidence_score: 0,
    evidence_ids: ["a"],
    contradictions: [],
    affected_services: ["db"],
    suspect_commit: null,
    alternatives: [],
    verification_steps: [],
    runbook_ids: [],
    model_route: "offline",
    cache_status: "bypass",
    latency_ms: 0,
    token_usage: null,
    estimated_cost: null,
    clusters: [],
    passages: [],
    breakdown: { direct: 0, corroboration: 0, ordering: 0, origin: 0 },
    evidence: [
      {
        id: "a",
        service: "db",
        occurred_at: timestamp,
        message: "timeout",
        tool: "fetch_related_logs",
      },
    ],
    limitations: [],
    simulated: true,
    prior_incident_id: null,
  };
  return {
    version: 1,
    scenario_id: "ambiguous",
    run_id: "run",
    mode: "simulated",
    events: [
      { offset_ms: 0, label: "start" },
      { offset_ms: 5, label: "end" },
    ],
    incident: {
      id: "test",
      severity: "warning",
      services: ["db"],
      created_at: timestamp,
      status: "completed",
      revision: 1,
      result,
      history: [],
    },
  };
}
test("accepts an ordered simulated recording", () =>
  assert.deepEqual(recording.parse(sample()), sample()));
test("rejects duplicate recordings", () =>
  assert(!recordings.safeParse([sample(), sample()]).success));
for (const [label, change] of Object.entries({
  "API key": (r) => (r.events[0].label = "api_key=canary"),
  "local path": (r) => (r.events[0].label = "/var/lib/data"),
  "unfinished": (r) => (r.incident.status = "investigating"),
  "invalid score": (r) => (r.incident.result.evidence_score = 100),
  "unknown fields": (r) => (r.headers = {}),
  "unsafe payload": (r) => (r.events[0].label = "Bearer canary"),
  "false cache hit": (r) => (r.incident.result.cache_status = "hit"),
  "fabricated citation": (r) => (r.incident.result.evidence_ids = ["b"]),
  "missing provenance": (r) => delete r.run_id,
  "incorrect mode": (r) => (r.incident.result.simulated = false),
  "out-of-order events": (r) => (r.events[0].offset_ms = 100),
  "unsupported diagnosis": (r) => (r.incident.result.outcome = "diagnosed"),
})) {
  test("rejects " + label, () => {
    const r = sample();
    change(r);
    assert(!recording.safeParse(r).success);
  });
}

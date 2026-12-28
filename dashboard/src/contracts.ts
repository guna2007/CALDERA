import { z } from "zod";

export const scenarios = {
  pool: [
    "Database pool exhaustion",
    "Compare a pool timeout with the connection metric.",
  ],
  cascade: [
    "Cascading dependency failure",
    "Trace the earliest fault across affected services.",
  ],
  deploy: [
    "Deployment regression",
    "Match a new failure to the rollout that preceded it.",
  ],
  ambiguous: [
    "Ambiguous symptoms",
    "See why repeated symptoms alone cannot identify a cause.",
  ],
  cache: [
    "Verified cache reuse",
    "Check whether a reviewed resolution matches the current evidence.",
  ],
  outage: [
    "Model outage",
    "Inspect the clues that remain when the model is unavailable.",
  ],
} as const;
export const ids = Object.keys(scenarios) as (keyof typeof scenarios)[];
const id = z.string().min(1);
const strings = z.array(id);
const timestamp = id.refine((t) => !Number.isNaN(Date.parse(t)));
const number = z.number().nonnegative();
export const result = z
  .strictObject({
    incident_id: id,
    revision: z.int().positive(),
    outcome: z.enum(["diagnosed", "degraded", "inconclusive"]),
    root_cause: id.nullable(),
    evidence_score: number.max(100),
    evidence_ids: strings,
    contradictions: strings,
    affected_services: strings,
    suspect_commit: id.nullable(),
    alternatives: strings,
    verification_steps: strings,
    runbook_ids: strings,
    model_route: id,
    cache_status: z.enum(["hit", "miss", "bypass"]),
    latency_ms: number,
    token_usage: z.strictObject({ input: number, output: number }).nullable(),
    estimated_cost: number.nullable(),
    clusters: z.array(
      z.strictObject({
        service: id,
        template: id,
        count: z.int().positive(),
        first: timestamp,
        last: timestamp,
        example_ids: strings,
      }),
    ),
    passages: z.array(z.strictObject({ id, text: id })),
    breakdown: z.strictObject({
      direct: number.max(40),
      corroboration: number.max(25),
      ordering: number.max(20),
      origin: number.max(15),
    }),
    evidence: z.array(
      z.strictObject({
        id,
        service: id,
        occurred_at: timestamp,
        message: id,
        tool: z.enum(["fetch_recent_git_commits", "check_service_health", "query_trace_dependencies", "fetch_related_logs"]),
      }),
    ),
    limitations: strings,
    simulated: z.boolean(),
    prior_incident_id: id.nullable(),
  })
  .refine(
    (r) =>
      r.evidence_ids.every((i) => r.evidence.some((e) => e.id === i)) &&
      r.runbook_ids.every((i) => r.passages.some((p) => p.id === i)),
    "Unknown citation",
  )
  .refine(
    (r) => Object.values(r.breakdown).reduce((a,b) => a+b, 0) === r.evidence_score,
    "Inconsistent evidence score",
  )
  .refine(
    (r) =>
      r.outcome === "diagnosed"
        ? !!r.root_cause &&
          r.evidence_score >= 75 &&
          ["fetch_related_logs", "check_service_health"].every(tool =>
            r.evidence.some(e => e.tool === tool && r.evidence_ids.includes(e.id))) &&
          r.breakdown.direct === 40 &&
          r.breakdown.corroboration === 25 &&
          !r.contradictions.length
        : !r.root_cause,
    "Unsupported cause",
  )
  .refine(
    (r) =>
      r.cache_status !== "hit" ||
      (!!r.prior_incident_id && r.prior_incident_id !== r.incident_id),
    "Missing provenance",
  );
export const incident = z.strictObject({
  id,
  severity: id,
  services: strings,
  created_at: timestamp,
  status: id,
  revision: z.int().nonnegative(),
  result: result.nullable(),
  history: z.array(result),
});
const unsafe =
  /(?:authorization|cookie\s*[:=]|client[_-]?secret|refresh[_-]?token|private key|(?:gh[pousr]_|AKIA)[\w-]{8,}|sk-[a-z0-9]{12}|(?:password|token|secret|api[_-]?key)[\\\x22\x27]*\s*[:=]|\/(?:var|opt|root|app|mnt|srv|usr|private)\/|bearer\s+|https?:\/\/|[a-z]:[\\/]|\/(?:users|home|tmp|etc)\/|\S+@\S+\.\S+)/i;
export const recording = z
  .strictObject({
    version: z.literal(1),
    scenario_id: z.enum(ids),
    run_id: id,
    mode: z.literal("simulated"),
    events: z
      .array(z.strictObject({ offset_ms: z.int().nonnegative(), label: id }))
      .nonempty(),
    incident,
  })
  .refine(
    (r) =>
      r.events.every(
        (event, i, all) => !i || event.offset_ms >= all[i - 1].offset_ms,
      ),
    "Events out of order",
  )
  .refine(
    ({ incident: i, scenario_id }) =>
      i.status === "completed" && i.revision === 1 && !i.history.length &&
      (i.result?.cache_status !== "hit" || (scenario_id === "cache" && i.result.model_route === "verified-reuse")) &&
      !!i.result &&
      i.revision === i.result.revision &&
      [i.result, ...i.history].every(
        (r) => r.simulated && r.incident_id === i.id,
      ),
    "Invalid provenance",
  )
  .refine((r) => !unsafe.test(JSON.stringify(r)), "Unsafe recording");
export const recordings = z
  .array(recording)
  .refine(
    (rs) =>
      ["scenario_id", "run_id"].every(
        (key) =>
          new Set(rs.map((r) => r[key as "run_id" | "scenario_id"])).size ===
          rs.length,
      ),
    "Duplicate recording",
  );
export type Incident = z.infer<typeof incident>;
export type Result = z.infer<typeof result>;
export type Recording = z.infer<typeof recording>;

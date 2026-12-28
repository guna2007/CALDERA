import "./audit.mjs";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { recordings, ids } from "../src/contracts.ts";
const runs = recordings.parse(JSON.parse(readFileSync("src/replays.json")));
for (const id of ids) {
  const run = runs.find((r) => r.scenario_id === id);
  assert(run, "Missing recording for " + id);
  const result = run.incident.result;
  assert.equal(
    result.outcome,
    id === "ambiguous"
      ? "inconclusive"
      : id === "outage"
        ? "degraded"
        : "diagnosed",
    id,
  );
  if (id === "cache")
    assert.equal(result.cache_status, "hit", "No verified cache hit");
}
console.log("All recordings validated");

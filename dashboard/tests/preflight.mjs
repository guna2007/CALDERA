import { readFileSync } from "node:fs";
import { recordings } from "../src/contracts.ts";

// Reject unexpected fields before Vite can embed them, even in unpublished builds.
if (!recordings.safeParse(JSON.parse(readFileSync("src/replays.json"))).success)
  throw new Error("Invalid recording. Re-export before building.");

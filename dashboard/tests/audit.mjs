import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
const dir = "dist/replay";
const paths = readdirSync(dir, { recursive: true, withFileTypes: true }).filter(
  (f) => f.isFile(),
);
assert(paths.length > 1);
for (const file of paths) {
  const body = readFileSync(file.parentPath + "/" + file.name, "utf8");
  assert.match(file.name, /^(index\.html|index-[\w-]+\.(js|css))$/);
  assert.doesNotMatch(
    body,
    /\/api\/(gateway|feedback)|\/v1\/|127\.0\.0\.1:|Bearer |Authorization:|corrected_cause|Submit review|Reviewer token|demo-runs|\.env\b|fixtures[\\/]|<script[^>]*src="(?:\/|http)/i,
    file.name,
  );
}
console.log("Replay bundle inspected", paths.length, "files");

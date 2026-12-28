import { useEffect, useState, type FormEvent } from "react";
import { z } from "zod";
import { incident, type Incident } from "./contracts";
import { Layout, useRoute, Overview, Explorer, Investigation } from "./views";
async function request(
  path: string,
  token: string,
  body?: unknown,
  feedback = false,
  signal?: AbortSignal,
) {
  if (!token) throw new Error("A scoped token is required.");
  const r = await fetch(
    "/api/" + (feedback ? "feedback" : "gateway") + "/v1/" + path,
    {
      method: body ? "POST" : "GET",
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
      body: body ? JSON.stringify(body) : undefined,
      signal: signal
        ? AbortSignal.any([signal, AbortSignal.timeout(12000)])
        : AbortSignal.timeout(12000),
      redirect: "error",
      cache: "no-store",
    },
  );
  if (r.status === 409) {
    const conflict = await r.json().catch(() => null);
    if (conflict?.detail === "Revision already verified")
      throw new Error("This revision already has a verified resolution.");
    throw new Error(
      feedback
        ? "Stale revision. Refresh and review the current evidence before resubmitting."
        : "A demo is already running.",
    );
  }
  if (r.status === 422) throw new Error("Invalid review or demo fields. Check the evidence and field lengths.");
  if ([401, 403].includes(r.status))
    throw new Error("Access denied. Check the token scope.");
  if (r.status === 429)
    throw new Error("Rate limit reached. Try again shortly.");
  if (!r.ok) throw new Error("Backend unavailable (" + r.status + ").");
  return r.status === 204 ? null : r.json();
}
function failure(e: unknown) {
  return e instanceof Error && e.constructor === Error
    ? e.message
    : "Could not reach the backend or validate its response.";
}
function Review({ item, token }: { item: Incident; token: string }) {
  const [status, set] = useState(""),
    [busy, wait] = useState(false);
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const evidence_ids = data.getAll("evidence_ids");
    const verified = data.has("verified");
    const corrected_cause =
      data.get("corrected_cause")?.toString().trim() || undefined;
    const resolution = data.get("resolution")?.toString().trim() || undefined;
    if (verified && (!evidence_ids.length || !corrected_cause || !resolution))
      return set(
        "Verification requires a cause, resolution and supporting evidence.",
      );
    wait(true);
    set("");
    try {
      await request(
        "incidents/" + item.id + "/feedback",
        token,
        {
          revision: item.revision,
          rating: data.get("rating"),
          corrected_cause,
          resolution,
          evidence_ids,
          verified,
          resolve: data.has("resolve"),
        },
        true,
      );
      set("Review saved. Refresh to check incident status.");
    } catch (e) {
      set(failure(e));
    } finally {
      wait(false);
    }
  }
  return (
    <form className="panel pad" onSubmit={save}>
      <h2>Review revision {item.revision}</h2>
      <label>
        Rating
        <select name="rating">
          <option>helpful</option>
          <option>unhelpful</option>
        </select>
      </label>
      <label>
        Corrected cause
        <textarea name="corrected_cause" maxLength={500} />
      </label>
      <label>
        Resolution
        <textarea name="resolution" maxLength={2000} />
      </label>
      <fieldset>
        <legend>Supporting evidence</legend>
        {item.result?.evidence.map((e) => (
          <label key={e.id}>
            <input name="evidence_ids" value={e.id} type="checkbox" />
            {e.id} · {e.message}
          </label>
        ))}
      </fieldset>
      <label>
        <input type="checkbox" name="verified" />I verified this cause and
        resolution for knowledge reuse
      </label>
      <label>
        <input type="checkbox" name="resolve" />
        Resolve this incident
      </label>
      <button className="primary" disabled={busy}>
        Submit review
      </button>
      <p role="status">{status}</p>
    </form>
  );
}
const list = z.object({
  items: z.array(incident),
  total: z.int().nonnegative(),
});
const demo = z.object({
  status: z.enum(["running", "completed", "failed"]),
  incident_id: z.string().nullable(),
});
function Run({
  scenario,
  read,
  review,
}: {
  scenario: string;
  read: string;
  review: string;
}) {
  const [busy, wait] = useState(false),
    [status, set] = useState("");
  const [controller] = useState(() => new AbortController());
  useEffect(() => () => controller.abort(), [controller]);
  async function start() {
    wait(true);
    set("Running synthetic incident…");
    const signal = AbortSignal.any([
      controller.signal,
      AbortSignal.timeout(150000),
    ]);
    try {
      const { run_id } = z
        .object({ run_id: z.string() })
        .parse(
          await request(
            "demo-runs",
            review,
            { scenario_id: scenario },
            false,
            signal,
          ),
        );
      while (!signal.aborted) {
        await new Promise((resolve) => setTimeout(resolve, 1200));
        const d = demo.parse(
          await request("demo-runs/" + run_id, read, undefined, false, signal),
        );
        if (d.status === "running") continue;
        if (d.status === "failed" || !d.incident_id)
          throw new Error("Demo failed.");
        location.hash = "#/incident/" + d.incident_id;
        return;
      }
      set("Demo timed out.");
    } catch (e) {
      set(failure(e));
    } finally {
      wait(false);
    }
  }
  return review ? (
    <>
      <button className="primary" disabled={busy} onClick={start}>
        Run scenario
      </button>
      <p role="status">{status}</p>
    </>
  ) : (
    <p>A reviewer token is required to run scenarios.</p>
  );
}
function Console({ read, review }: { read: string; review: string }) {
  const { view, key, scenario } = useRoute();
  const [page, go] = useState(0),
    [refresh, update] = useState(0);
  const [result, set] = useState<z.infer<typeof list>>(),
    [error, report] = useState("");
  useEffect(() => {
    const control = new AbortController();
    const get = (path: string) =>
      request(path, read, undefined, false, control.signal);
    set(undefined);
    report("");
    if (view === "scenarios") return;
    const load = async () => {
      if (view === "incident") {
        if (!/^[\w-]+$/.test(key || ""))
          throw new Error("Invalid incident ID.");
        return {
          items: [incident.parse(await get("incidents/" + key))],
          total: 1,
        };
      }
      return list.parse(await get("incidents?limit=20&offset=" + page * 20));
    };
    load()
      .then((data) => {
        if (!control.signal.aborted) set(data);
      })
      .catch((e) => {
        if (!control.signal.aborted) report(failure(e));
      });
    return () => control.abort();
  }, [view, key, page, refresh, read]);
  const actions = <button onClick={() => update((n) => n + 1)}>Refresh</button>;
  if (view === "scenarios")
    return (
      <Explorer active={scenario}>
        <Run key={scenario} scenario={scenario} read={read} review={review} />
      </Explorer>
    );
  if (error)
    return (
      <p role="alert">
        {error} {actions}
      </p>
    );
  if (!result) return <p role="status">Loading incidents…</p>;
  const item = result.items[0];
  if (view === "incident")
    return (
      <Investigation key={key} item={item} actions={actions}>
        {item?.result &&
          (review ? (
            <Review key={item.id + item.revision} item={item} token={review} />
          ) : (
            <p>Reviewer access required for feedback.</p>
          ))}
      </Investigation>
    );
  return (
    <>
      <Overview items={result.items} actions={actions} />
      <div className="row">
        <button disabled={!page} onClick={() => go((n) => n - 1)}>
          Previous
        </button>
        Filters and counts apply to page {page + 1} · {result.total} total
        <button
          disabled={(page + 1) * 20 >= result.total}
          onClick={() => go((n) => n + 1)}
        >
          Next
        </button>
      </div>
    </>
  );
}
export default function Live() {
  const { view } = useRoute();
  const [keys, setKeys] = useState<{ read: string; review: string }>();
  return (
    <Layout mode="Private · Live console" view={view}>
      {keys ? (
        <>
          <button onClick={() => setKeys(undefined)}>Disconnect</button>
          <Console {...keys} />
        </>
      ) : (
        <form
          className="panel pad login"
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault();
            const data = new FormData(e.currentTarget);
            setKeys({
              read: String(data.get("read")).trim(),
              review: String(data.get("review")).trim(),
            });
          }}
        >
          <h1>Connect to CALDERA</h1>
          <p>Tokens stay in memory until you disconnect or refresh.</p>
          <label>
            Read token
            <input name="read" type="password" required autoComplete="off" />
          </label>
          <label>
            Reviewer token (optional)
            <input name="review" type="password" autoComplete="off" />
          </label>
          <button className="primary">Connect</button>
        </form>
      )}
    </Layout>
  );
}

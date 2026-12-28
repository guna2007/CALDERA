import { useEffect, useState, type ReactNode } from "react";
import { ids, scenarios, type Incident, type Result } from "./contracts";

export function useRoute() {
  const [hash, set] = useState(location.hash);
  useEffect(() => {
    const change = () => {
      set(location.hash);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  const [view, key] = hash.slice(2).split("/");
  const scenario = ids.find((id) => id === key) ?? "cascade";
  return { view, key, scenario };
}
export function Layout({
  mode,
  view,
  children,
}: {
  mode: string;
  view: string;
  children: ReactNode;
}) {
  const explore = view === "scenarios";
  return (
    <>
      <header>
        <div className="bar">
          <a href="#/" className="brand">
            <svg
              width="36"
              height="36"
              viewBox="0 0 36 36"
              fill="none"
              stroke="#ff754e"
              strokeWidth="3.5"
              aria-hidden="true"
            >
              <path d="M30 10 18 3 5 10v16l13 7 12-7M28 16l-10-6-7 4v8l7 4 10-6" />
              <path d="M17 18h15" />
            </svg>
            CALDERA
          </a>
          <nav>
            <a href="#/" aria-current={!explore ? "page" : undefined}>
              Incidents
            </a>
            <a
              href="#/scenarios/cascade"
              aria-current={explore ? "page" : undefined}
            >
              Scenario explorer
            </a>
          </nav>
          <span className="mode">{mode}</span>
        </div>
      </header>
      <main>{children}</main>
      <footer>
        CALDERA &nbsp; / &nbsp; Synthetic operational data &nbsp; · &nbsp; All
        times UTC
      </footer>
    </>
  );
}
const time = (s: string) =>
  new Date(s).toISOString().replace("T", " ").slice(0, 19);
function Badge({ label }: { label: string }) {
  return <span className={"badge " + label}>{label}</span>;
}
export function Overview({
  items,
  names = {},
  actions,
}: {
  items: Incident[];
  names?: Record<string, string>;
  actions?: ReactNode;
}) {
  const [search, setSearch] = useState(""),
    [filter, setFilter] = useState(""),
    [severity, setSeverity] = useState("");
  const rows = items.filter(
    (i) =>
      (!filter || filter === i.result?.outcome) &&
      (!severity || severity === i.severity) &&
      [i.id, names[i.id], ...i.services]
        .join(" ")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );
  const outcomes = ["diagnosed", "inconclusive", "degraded"];
  return (
    <>
      <div className="row">
        <h1>Incident overview</h1>
        {actions}
      </div>
      <section className="metrics" aria-label="Filtered counts">
        {["all incidents", ...outcomes].map((label, index) => (
          <div key={label}>
            <span className={index ? "dot " + label : ""}>{label}</span>
            <strong>
              {index
                ? rows.filter((i) => i.result?.outcome === label).length
                : rows.length}
            </strong>
          </div>
        ))}
      </section>
      <section className="panel list">
        <div className="filters">
          <input
            aria-label="Search incidents"
            type="search"
            placeholder="Search by service or incident ID"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            aria-label="Severity"
            value={severity}
            onChange={(e) => setSeverity(e.target.value)}
          >
            <option value="">All severities</option>
            {[...new Set(items.map((i) => i.severity))].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <select
            aria-label="Outcome"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="">All outcomes</option>
            {outcomes.map((o) => (
              <option key={o}>{o}</option>
            ))}
          </select>
        </div>
        {!rows.length ? (
          <p className="pad">No incidents to display.</p>
        ) : (
          <table>
            <thead>
              <tr>
                {[
                  "Incident",
                  "Severity",
                  "Affected services",
                  "Outcome",
                  "Created (UTC)",
                  "",
                ].map((t) => (
                  <th key={t}>{t}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((i) => (
                <tr key={i.id}>
                  <td>
                    <a href={"#/incident/" + i.id}>
                      {names[i.id] || i.services.join(" / ")}
                      <code title={i.id}>{i.id}</code>
                    </a>
                  </td>
                  <td data-label="Severity">
                    <span className={"sev " + i.severity.toLowerCase()}>
                      {i.severity}
                    </span>
                  </td>
                  <td data-label="Services">
                    <div className="tags">
                      {i.services.map((s) => (
                        <span key={s}>{s}</span>
                      ))}
                    </div>
                  </td>
                  <td data-label="Outcome">
                    <Badge label={i.result?.outcome ?? i.status} />
                  </td>
                  <td data-label="Created">
                    <time>{time(i.created_at)}</time>
                  </td>
                  <td>
                    <a
                      href={"#/incident/" + i.id}
                      aria-label={"Investigate " + i.id}
                    >
                      →
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
export function Explorer({
  active,
  children,
}: {
  active: keyof typeof scenarios;
  children: ReactNode;
}) {
  return (
    <>
      <h1>Scenario explorer</h1>
      <div className="columns explorer">
        <aside className="panel">
          {ids.map((id, i) => (
            <a
              key={id}
              href={"#/scenarios/" + id}
              aria-current={active === id ? "page" : undefined}
            >
              <code>0{i + 1}</code>
              {scenarios[id][0]}
            </a>
          ))}
        </aside>
        <section className="panel pad">
          <h2>{scenarios[active][0]}</h2>
          <p>{scenarios[active][1]}</p>
          {children}
        </section>
      </div>
    </>
  );
}
function Notes({ title, items }: { title: string; items: string[] }) {
  return (
    <>
      <h3>{title}</h3>
      {items.length ? (
        <ul>
          {items.map((v, i) => (
            <li key={i}>{v}</li>
          ))}
        </ul>
      ) : (
        <p>None recorded</p>
      )}
    </>
  );
}
function Findings({ r }: { r: Result }) {
  const points = {
    direct: ["Direct signal", 40],
    corroboration: ["Corroboration", 25],
    ordering: ["Event order", 20],
    origin: ["Origin or path", 15],
  } as const;
  const cite = (id: string) => document.getElementById("cite-" + id)?.focus();
  return (
    <>
      <div className={"verdict " + r.outcome}>
        <Badge label={r.outcome} />
        <h2>
          {r.root_cause ??
            (r.outcome === "inconclusive"
              ? "Inconclusive — Needs Human Investigation"
              : "Model unavailable — review the evidence manually")}
        </h2>
        {r.outcome === "inconclusive" && (
          <p>
            {!r.breakdown.direct
              ? "Missing a direct fault signal."
              : !r.breakdown.corroboration
                ? "Missing independent confirmation."
                : "Evidence is contradictory or insufficient."}
          </p>
        )}
        {r.limitations
          .filter((s) => !/^Inconclusive . Needs Human Investigation$/i.test(s))
          .map((s, i) => (
            <p key={i}>{s}</p>
          ))}
        <div className="tags">
          {r.evidence_ids.map((id, index) => {
            const signal = r.evidence.find((e) => e.id === id)!;
            const label: Record<string, string> = {
              fetch_related_logs: "log",
              check_service_health: "health",
              query_trace_dependencies: "trace",
              fetch_recent_git_commits: "commit",
            };
            return (
              <button key={id} title={id} onClick={() => cite(id)}>
                {index + 1} · {signal.service}{" "}
                {label[signal.tool] ?? signal.tool}
              </button>
            );
          })}
          {r.runbook_ids.map((id) => (
            <button key={id} onClick={() => cite(id)}>
              {id}
            </button>
          ))}
        </div>
      </div>
      <div className="columns">
        <div>
          <section className="panel pad">
            <h2>Evidence timeline</h2>
            <ol className="timeline">
              {[...r.evidence]
                .sort(
                  (a, b) =>
                    Date.parse(a.occurred_at) - Date.parse(b.occurred_at) ||
                    a.id.localeCompare(b.id),
                )
                .map((e) => (
                  <li key={e.id} id={"cite-" + e.id} tabIndex={-1}>
                    <time>{time(e.occurred_at)}</time> ·{" "}
                    <strong>{e.service}</strong>
                    <p>{e.message}</p>
                    <code>
                      {e.tool} · {e.id}
                    </code>
                  </li>
                ))}
            </ol>
          </section>
          <section className="panel pad">
            <h2>Alert clusters</h2>
            {r.clusters.map((c, i) => (
              <p key={i}>
                <strong>
                  {c.count} × {c.service}
                </strong>{" "}
                {c.template}
                <code>
                  {time(c.first)} – {time(c.last)}
                </code>
              </p>
            ))}
          </section>
          <section className="panel pad">
            <h2>Runbook passages</h2>
            {r.passages.length ? (
              r.passages.map((p) => (
                <p key={p.id} id={"cite-" + p.id} tabIndex={-1}>
                  <code>{p.id}</code>
                  {p.text}
                </p>
              ))
            ) : (
              <p>No matching passages.</p>
            )}
          </section>
        </div>
        <div>
          <section className="panel pad">
            <div className="row">
              <h2>Evidence score</h2>
              <strong>{r.evidence_score} / 100</strong>
            </div>
            {Object.entries(r.breakdown).map(([k, v]) => {
              const [label, max] = points[k as keyof typeof points];
              return (
                <div key={k}>
                  <div className="row">
                    {label}
                    <span>
                      {v} / {max}
                    </span>
                  </div>
                  <progress value={v} max={max} aria-label={label} />
                </div>
              );
            })}
            <p>
              Rule-based score. Diagnosis requires 75 points, direct evidence,
              independent confirmation and no major contradiction.
            </p>
          </section>
          <section className="panel pad">
            <h2>Manual verification</h2>
            <ol>
              {r.verification_steps.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ol>
            <Notes title="Contradictions" items={r.contradictions} />
            <Notes title="Alternative hypotheses" items={r.alternatives} />
            <h3>Suspect commit</h3>
            {r.suspect_commit ?? "Unknown"}
          </section>
          <section className="panel pad">
            <h2>Execution</h2>
            <dl>
              {Object.entries({
                Provider: r.simulated
                  ? "Deterministic simulation"
                  : "Model inference",
                Route: r.model_route,
                Cache: r.cache_status,
                "Prior incident": r.prior_incident_id ?? "None",
                Latency: r.latency_ms === 0 ? "< 1 ms" : r.latency_ms + " ms",
                "Tokens in / out": r.token_usage
                  ? r.token_usage.input + " / " + r.token_usage.output
                  : "Unavailable",
                "Estimated cost":
                  r.estimated_cost === null
                    ? "Unavailable"
                    : "$" + r.estimated_cost + " USD",
              }).map(([k, v]) => (
                <div className="row" key={k}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
          </section>
        </div>
      </div>
    </>
  );
}
export function Investigation({
  item,
  actions,
  children,
}: {
  item?: Incident;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  const [revision, setRevision] = useState(0);
  if (!item)
    return (
      <p role="alert">
        Incident unavailable. <a href="#/">Return to overview</a>
      </p>
    );
  const r = revision
    ? item.history.find((h) => h.revision === revision)
    : item.result;
  return (
    <>
      <a href="#/">← All incidents</a>
      <div className="row">
        <h1>{item.services.join(" / ")}</h1>
        {actions}
      </div>
      <div className="tags">
        <code>{item.id}</code>
        {item.severity} · {item.status} · {time(item.created_at)}
        <select
          aria-label="Revision"
          value={revision}
          onChange={(e) => setRevision(+e.target.value)}
        >
          <option value="0">Latest · v{item.revision}</option>
          {item.history
            .filter((h) => h.revision !== item.revision)
            .map((h) => (
              <option value={h.revision} key={h.revision}>
                v{h.revision}
              </option>
            ))}
        </select>
      </div>
      {r ? <Findings r={r} /> : <p>Investigation result unavailable.</p>}
      {!revision && children}
    </>
  );
}

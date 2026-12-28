import { useState, useEffect } from "react";
import data from "./replays.json";
import { ids, recordings, scenarios, type Recording } from "./contracts";
import { Layout, useRoute, Overview, Explorer, Investigation } from "./views";
const validated = recordings.safeParse(data);
function Player({ record }: { record?: Recording }) {
  const [at, setAt] = useState(0),
    [playing, play] = useState(false);
  const events = record?.events ?? [];
  const complete = at >= events.length;
  useEffect(() => {
    if (!playing || complete) return;
    const timer = setTimeout(
      () => setAt((i) => i + 1),
      Math.min(
        30000 / events.length,
        400 + (events[at].offset_ms - (events[at - 1]?.offset_ms ?? 0)) / 5,
      ),
    );
    return () => clearTimeout(timer);
  }, [playing, at, events, complete]);
  if (!record) return <p role="status">Recording unavailable</p>;
  const seek = (n: number) => {
    play(false);
    setAt(n);
  };
  return (
    <div className="player">
      <div className="row">
        <strong>Accelerated playback</strong>
        <time>
          {at} / {events.length} events
        </time>
      </div>
      <progress aria-label="Played events" max={events.length} value={at} />
      <div className="tags">
        <button
          className="primary"
          onClick={() => {
            if (complete) setAt(0);
            play(!playing || complete);
          }}
        >
          {playing && !complete ? "Pause" : "Play"}
        </button>
        <button onClick={() => seek(0)}>Restart</button>
        <button disabled={complete} onClick={() => seek(at + 1)}>
          Step
        </button>
        <button onClick={() => seek(events.length)}>Jump to result</button>
      </div>
      <ol className="timeline" aria-live="polite">
        {events.slice(0, at).map((e, i) => (
          <li key={i}>
            <time>+{e.offset_ms} ms</time> {e.label}
          </li>
        ))}
      </ol>
      {complete && (
        <div className="row">
          <strong>
            {record.incident.result?.root_cause ??
              record.incident.result?.outcome}
          </strong>
          <a className="primary" href={"#/incident/" + record.incident.id}>
            Inspect evidence →
          </a>
        </div>
      )}
    </div>
  );
}
export default function Replay() {
  const { view, key, scenario } = useRoute();
  const runs = validated.data ?? [];
  const selected = runs.find((r) => r.incident.id === key);
  return (
    <Layout mode="Recorded simulation · Deterministic provider" view={view}>
      {!validated.success ? (
        <p role="alert">Recordings unavailable. Validation failed.</p>
      ) : view === "scenarios" ? (
        <Explorer active={scenario}>
          <Player
            key={scenario}
            record={runs.find((r) => r.scenario_id === scenario)}
          />
        </Explorer>
      ) : view === "incident" ? (
        <Investigation
          key={key}
          item={selected?.incident}
          actions={
            selected && (
              <a
                className="primary"
                href={"#/scenarios/" + selected.scenario_id}
              >
                Replay scenario
              </a>
            )
          }
        />
      ) : (
        <>
          <Overview
            items={runs.map((r) => r.incident)}
            names={Object.fromEntries(
              runs.map((r) => [r.incident.id, scenarios[r.scenario_id][0]]),
            )}
            actions={
              <a className="primary" href="#/scenarios/cascade">
                Explore a cascade →
              </a>
            }
          />
          {ids
            .filter((id) => !runs.some((r) => r.scenario_id === id))
            .map((id) => (
              <p key={id}>{scenarios[id][0]} · Recording unavailable</p>
            ))}
        </>
      )}
    </Layout>
  );
}

CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE alerts (
 id text PRIMARY KEY, dedup text UNIQUE NOT NULL, fingerprint text NOT NULL,
 environment text NOT NULL, service text NOT NULL, occurred_at timestamptz NOT NULL,
 received timestamptz DEFAULT now(), trace_id text, body jsonb NOT NULL, template text NOT NULL
);
CREATE INDEX alert_events ON alerts(environment,service,occurred_at);
CREATE INDEX traces ON alerts(trace_id);
CREATE TABLE incidents (
 id text PRIMARY KEY, environment text NOT NULL, severity text NOT NULL,
 created_at timestamptz DEFAULT now(), first_at timestamptz, last_at timestamptz,
 status text NOT NULL DEFAULT 'collecting', revision int NOT NULL DEFAULT 1
);
CREATE INDEX candidates ON incidents(environment,first_at,last_at) WHERE status <> 'resolved';
CREATE TABLE memberships (alert_id text PRIMARY KEY REFERENCES alerts, incident_id text REFERENCES incidents, revision int NOT NULL);
CREATE INDEX members ON memberships(incident_id,revision);
CREATE TABLE jobs (
 id text PRIMARY KEY, incident_id text REFERENCES incidents, revision int NOT NULL,
 status text NOT NULL DEFAULT 'queued', attempts int DEFAULT 0, lease timestamptz, owner text, due timestamptz,
 UNIQUE(incident_id,revision)
);
CREATE INDEX pending_jobs ON jobs(status,lease);
CREATE TABLE revisions (job_id text PRIMARY KEY REFERENCES jobs, result jsonb NOT NULL, finished timestamptz DEFAULT now());
CREATE TABLE evidence (job_id text REFERENCES revisions, id text, body jsonb NOT NULL, PRIMARY KEY(job_id,id));
CREATE TABLE outbox (
 id bigserial PRIMARY KEY, kind text NOT NULL, ref text NOT NULL, context jsonb NOT NULL,
 due timestamptz NOT NULL DEFAULT now(), sent timestamptz
);
CREATE INDEX pending ON outbox(due,id) WHERE sent IS NULL;
CREATE TABLE feedback (id text PRIMARY KEY, job_id text REFERENCES revisions, reviewer text NOT NULL, body jsonb NOT NULL, created_at timestamptz DEFAULT now());
CREATE TABLE audit (job_id text REFERENCES jobs, actor text NOT NULL, created_at timestamptz DEFAULT now());
CREATE TABLE runs (id text PRIMARY KEY, scenario text, status text DEFAULT 'running', created_at timestamptz DEFAULT now(), incident_id text REFERENCES incidents);
CREATE TABLE heartbeat (id int PRIMARY KEY, seen timestamptz);

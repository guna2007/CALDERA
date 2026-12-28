CREATE TABLE knowledge (
    version bigserial PRIMARY KEY,
    incident_id text NOT NULL,
    revision integer NOT NULL,
    UNIQUE(incident_id, revision),
    environment text NOT NULL,
    service text NOT NULL,
    deployment text,
    signature text NOT NULL,
    cause text NOT NULL,
    summary text NOT NULL,
    provenance jsonb NOT NULL,
    embedding vector(384),
    active boolean NOT NULL DEFAULT true
);
CREATE INDEX active_knowledge ON knowledge(environment, service, deployment) WHERE active;
CREATE TABLE knowledge_chunks (
    version bigint REFERENCES knowledge(version),
    part integer NOT NULL,
    content text NOT NULL,
    embedding vector(384),
    PRIMARY KEY(version, part)
);
CREATE TABLE inference_budget (
    id integer PRIMARY KEY CHECK(id = 1),
    reserved_nanos bigint NOT NULL
);
INSERT INTO inference_budget VALUES (1, 0);

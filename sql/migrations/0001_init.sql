-- Monitored projects, mirrored from projects/*.yaml at startup
CREATE TABLE projects (
    id text PRIMARY KEY,
    config jsonb NOT NULL,
    last_digest_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Errors grouped by fingerprint, one row per (project, fingerprint)
CREATE TABLE issues (
    id bigserial PRIMARY KEY,
    project_id text NOT NULL REFERENCES projects ON DELETE CASCADE,
    fingerprint text NOT NULL,
    environment text NOT NULL,
    service text NOT NULL,
    title text NOT NULL,
    level smallint NOT NULL,
    status text NOT NULL CHECK (status IN ('open', 'resolved')),
    first_seen timestamptz NOT NULL,
    last_seen timestamptz NOT NULL,
    count int NOT NULL DEFAULT 1,
    pending_count int NOT NULL DEFAULT 0,
    reopened_count int NOT NULL DEFAULT 0,
    last_event jsonb NOT NULL,
    UNIQUE (project_id, fingerprint)
);

-- Every stored log event
-- ponytail: plain table with DELETE retention; partition by day past ~1M events/month per project
CREATE TABLE events (
    id bigserial PRIMARY KEY,
    project_id text NOT NULL REFERENCES projects ON DELETE CASCADE,
    issue_id bigint REFERENCES issues ON DELETE SET NULL,
    source text NOT NULL,
    source_id text,
    environment text NOT NULL,
    service text NOT NULL,
    ts timestamptz NOT NULL,
    level smallint NOT NULL,
    message text NOT NULL,
    exception jsonb,
    context jsonb NOT NULL DEFAULT '{}',
    -- instance, region, logger, file, line, function, hint, platform_kind when set
    meta jsonb NOT NULL DEFAULT '{}',
    raw text NOT NULL,
    UNIQUE (project_id, source, source_id)
);
CREATE INDEX events_project_ts_idx ON events (project_id, ts);
-- Lets ON DELETE SET NULL find an issue's events without scanning the table
CREATE INDEX events_issue_idx ON events (issue_id) WHERE issue_id IS NOT NULL;

-- Alerts waiting to be sent, one row per channel
CREATE TABLE alerts_outbox (
    id bigserial PRIMARY KEY,
    project_id text NOT NULL REFERENCES projects ON DELETE CASCADE,
    channel text NOT NULL,
    kind text NOT NULL
        CHECK (kind IN ('new', 'reopened', 'digest', 'down', 'recovered', 'cap_reached')),
    payload jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'sent', 'failed', 'dropped')),
    attempts int NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    sent_at timestamptz,
    error text
);
-- claim_due
CREATE INDEX alerts_outbox_due_idx ON alerts_outbox (next_attempt_at) WHERE status = 'pending';
-- sent_count_since
CREATE INDEX alerts_outbox_sent_idx ON alerts_outbox (project_id, channel, sent_at)
    WHERE status = 'sent';

-- Health probe state per checked URL
CREATE TABLE health_state (
    project_id text REFERENCES projects ON DELETE CASCADE,
    url text,
    environment text NOT NULL,
    consecutive_failures int NOT NULL DEFAULT 0,
    is_down bool NOT NULL DEFAULT false,
    first_failure_at timestamptz,
    last_checked_at timestamptz,
    PRIMARY KEY (project_id, url)
);

-- Where each pull source left off
CREATE TABLE source_cursors (
    project_id text REFERENCES projects ON DELETE CASCADE,
    source text,
    key text,
    cursor text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, source, key)
);

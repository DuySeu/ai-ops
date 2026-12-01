-- name: insert_event
-- A repeated (project_id, source, source_id) inserts nothing and returns no row
INSERT INTO events (
    project_id, issue_id, source, source_id, environment, service,
    ts, level, message, exception, context, meta, raw
) VALUES (
    %(project_id)s, %(issue_id)s, %(source)s, %(source_id)s, %(environment)s, %(service)s,
    %(ts)s, %(level)s, %(message)s, %(exception)s, %(context)s, %(meta)s, %(raw)s
)
ON CONFLICT (project_id, source, source_id) DO NOTHING
RETURNING id;

-- name: delete_older_than
DELETE FROM events WHERE project_id = %(project_id)s AND ts < %(before)s;

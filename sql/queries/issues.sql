-- name: get_issue
SELECT id, status, count, pending_count, first_seen, last_seen, title, service
FROM issues WHERE project_id = %(project_id)s AND fingerprint = %(fingerprint)s;

-- name: create_issue
INSERT INTO issues (
    project_id, fingerprint, environment, service, title, level,
    status, first_seen, last_seen, last_event
) VALUES (
    %(project_id)s, %(fingerprint)s, %(environment)s, %(service)s, %(title)s, %(level)s,
    'open', %(ts)s, %(ts)s, %(last_event)s
)
ON CONFLICT (project_id, fingerprint) DO NOTHING
RETURNING id;

-- name: record_repeat
-- A reopen counts toward reopened_count; a plain repeat waits for the next digest.
-- An out-of-order (older) event is counted but keeps last_seen and last_event.
UPDATE issues SET
    count = count + 1,
    last_seen = GREATEST(last_seen, %(ts)s),
    last_event = CASE WHEN %(ts)s >= last_seen THEN %(last_event)s ELSE last_event END,
    status = CASE WHEN %(reopen)s THEN 'open' ELSE status END,
    reopened_count = reopened_count + CASE WHEN %(reopen)s THEN 1 ELSE 0 END,
    pending_count = pending_count + CASE WHEN %(reopen)s THEN 0 ELSE 1 END
WHERE project_id = %(project_id)s AND id = %(id)s;

-- name: take_pending
-- Returns the pending_count from before the reset; FOR UPDATE makes it see concurrent repeats
WITH old AS (
    SELECT id, pending_count FROM issues
    WHERE project_id = %(project_id)s AND pending_count > 0
    FOR UPDATE
), taken AS (
    UPDATE issues i SET pending_count = 0
    FROM old WHERE i.id = old.id
    RETURNING
        i.id, i.status, i.count, old.pending_count, i.first_seen, i.last_seen, i.title, i.service
)
SELECT * FROM taken ORDER BY last_seen DESC, id;

-- name: resolve_stale
UPDATE issues SET status = 'resolved'
WHERE project_id = %(project_id)s AND status = 'open' AND last_seen < %(before)s;

-- name: delete_resolved_older_than
DELETE FROM issues
WHERE project_id = %(project_id)s AND status = 'resolved' AND last_seen < %(before)s;

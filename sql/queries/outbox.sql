-- name: enqueue
INSERT INTO alerts_outbox (project_id, channel, kind, payload, created_at, next_attempt_at)
VALUES (%(project_id)s, %(channel)s, %(kind)s, %(payload)s, %(now)s, %(now)s);

-- name: claim_due
-- Global: the dispatcher serves every project; locked rows belong to another worker
SELECT id, project_id, channel, kind, payload, attempts FROM alerts_outbox
WHERE status = 'pending' AND next_attempt_at <= %(now)s
ORDER BY next_attempt_at, id
LIMIT %(limit)s
FOR UPDATE SKIP LOCKED;

-- name: mark_sent
UPDATE alerts_outbox
SET status = 'sent', attempts = attempts + 1, sent_at = %(now)s, error = NULL
WHERE id = %(id)s;

-- name: mark_retry
UPDATE alerts_outbox
SET attempts = attempts + 1, next_attempt_at = %(next_attempt_at)s, error = %(error)s
WHERE id = %(id)s;

-- name: mark_failed
UPDATE alerts_outbox SET status = 'failed', attempts = attempts + 1, error = %(error)s
WHERE id = %(id)s;

-- name: mark_dropped
UPDATE alerts_outbox SET status = 'dropped', error = %(reason)s WHERE id = %(id)s;

-- name: sent_count_since
-- A null project_id counts every project; cap notices never count toward a cap
SELECT count(*) FROM alerts_outbox
WHERE status = 'sent' AND kind <> 'cap_reached'
    AND channel = %(channel)s AND sent_at >= %(since)s
    AND (%(project_id)s::text IS NULL OR project_id = %(project_id)s);

-- name: cap_notice_sent_since
-- Pending notices count too, so only one is queued per day
SELECT EXISTS (
    SELECT 1 FROM alerts_outbox
    WHERE project_id = %(project_id)s AND channel = %(channel)s AND kind = 'cap_reached'
        AND status IN ('pending', 'sent') AND created_at >= %(since)s
);

-- name: delete_finished_older_than
-- Global retention of rows that will never be sent again
DELETE FROM alerts_outbox
WHERE status IN ('sent', 'failed', 'dropped') AND created_at < %(before)s;

-- name: save
INSERT INTO health_state (
    project_id, url, environment, consecutive_failures, is_down,
    first_failure_at, last_checked_at
) VALUES (
    %(project_id)s, %(url)s, %(environment)s, %(consecutive_failures)s, %(is_down)s,
    %(first_failure_at)s, %(last_checked_at)s
)
ON CONFLICT (project_id, url) DO UPDATE SET
    environment = EXCLUDED.environment,
    consecutive_failures = EXCLUDED.consecutive_failures,
    is_down = EXCLUDED.is_down,
    first_failure_at = EXCLUDED.first_failure_at,
    last_checked_at = EXCLUDED.last_checked_at;

-- name: ensure
INSERT INTO health_state (project_id, url, environment)
VALUES (%(project_id)s, %(url)s, %(environment)s)
ON CONFLICT (project_id, url) DO NOTHING;

-- name: get_for_update
SELECT project_id, url, environment, consecutive_failures, is_down,
    first_failure_at, last_checked_at
FROM health_state WHERE project_id = %(project_id)s AND url = %(url)s
FOR UPDATE;

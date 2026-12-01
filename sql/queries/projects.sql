-- name: upsert_project
INSERT INTO projects (id, config) VALUES (%(id)s, %(config)s)
ON CONFLICT (id) DO UPDATE SET config = EXCLUDED.config, updated_at = now();

-- name: get_last_digest_at
SELECT last_digest_at FROM projects WHERE id = %(project_id)s;

-- name: set_last_digest_at
UPDATE projects SET last_digest_at = %(at)s WHERE id = %(project_id)s;

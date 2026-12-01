-- name: get_cursor
SELECT cursor FROM source_cursors
WHERE project_id = %(project_id)s AND source = %(source)s AND key = %(key)s;

-- name: set_cursor
INSERT INTO source_cursors (project_id, source, key, cursor)
VALUES (%(project_id)s, %(source)s, %(key)s, %(cursor)s)
ON CONFLICT (project_id, source, key) DO UPDATE SET cursor = EXCLUDED.cursor, updated_at = now();

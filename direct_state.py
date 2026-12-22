"""Shared DB state for the isolated 3rd-account kinolar.tv uploader."""

DIRECT_SCHEMA = """
CREATE TABLE IF NOT EXISTS gm_direct_control (
    id integer PRIMARY KEY CHECK (id=1),
    enabled boolean NOT NULL DEFAULT false,
    lease text NOT NULL DEFAULT '',
    expires timestamptz NOT NULL DEFAULT now(),
    reason text NOT NULL DEFAULT '',
    last_scan timestamptz
);
INSERT INTO gm_direct_control(id) VALUES (1) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS gm_direct_queue (
    source_url text PRIMARY KEY,
    kinolar_id bigint,
    code text REFERENCES gm_films(code) ON DELETE SET NULL,
    title text NOT NULL,
    year text NOT NULL DEFAULT '',
    poster text NOT NULL DEFAULT '',
    info jsonb NOT NULL DEFAULT '{}',
    duration int NOT NULL DEFAULT 0,
    streams jsonb NOT NULL DEFAULT '{}',
    state text NOT NULL DEFAULT 'pending',
    attempts int NOT NULL DEFAULT 0,
    reason text NOT NULL DEFAULT '',
    updated timestamptz NOT NULL DEFAULT now()
);
"""


def direct_status(db):
    row = db.read(
        """SELECT enabled, reason, last_scan,
        (SELECT count(*) FROM gm_direct_queue WHERE state='pending') AS pending,
        (SELECT count(*) FROM gm_direct_queue WHERE state='running') AS running,
        (SELECT count(*) FROM gm_direct_queue WHERE state='done') AS done,
        (SELECT count(*) FROM gm_direct_queue WHERE state='skipped') AS skipped,
        (SELECT count(*) FROM gm_direct_queue WHERE state='error') AS errors,
        (SELECT title FROM gm_direct_queue WHERE state='running' ORDER BY updated DESC LIMIT 1) AS current
        FROM gm_direct_control WHERE id=1"""
    )[0]
    return dict(row)


def direct_control(db, action):
    with db.cursor() as cur:
        if action in ("start", "stop"):
            cur.execute(
                "UPDATE gm_direct_control SET enabled=%s, reason=%s WHERE id=1",
                (action == "start", "" if action == "start" else "To‘xtatilgan"),
            )
        elif action == "retry":
            cur.execute(
                "UPDATE gm_direct_queue SET state='pending', reason='', updated=now() WHERE state='error'"
            )
    return direct_status(db)

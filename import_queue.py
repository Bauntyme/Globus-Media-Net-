"""Persistent state shared by the bot and its optional Render worker."""

import os
import uuid


def embedded():
    return (
        bool(os.getenv("RENDER") or os.getenv("RENDER_EXTERNAL_URL"))
        and os.getenv("IMPORT_MODE", "web") == "web"
    )


def missing_keys():
    return [
        name
        for name in ("TG_API_ID", "TG_API_HASH", "TG_SESSION")
        if not os.getenv(name, "").strip()
    ]


SCHEMA = """
CREATE TABLE IF NOT EXISTS gm_import_control (
    id integer PRIMARY KEY CHECK (id=1),
    enabled boolean NOT NULL DEFAULT false,
    wait_until timestamptz NOT NULL DEFAULT now(),
    lease text NOT NULL DEFAULT '',
    expires timestamptz NOT NULL DEFAULT now(),
    reason text NOT NULL DEFAULT ''
);
INSERT INTO gm_import_control(id) VALUES (1) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS gm_import_queue (
    code text PRIMARY KEY REFERENCES gm_films(code) ON DELETE CASCADE,
    state text NOT NULL DEFAULT 'pending',
    attempts int NOT NULL DEFAULT 0,
    reason text NOT NULL DEFAULT '',
    updated timestamptz NOT NULL DEFAULT now()
);
"""


class Paused(Exception):
    pass


class ImportQueue:
    def __init__(self, db):
        self.db = db
        self.owner = uuid.uuid4().hex
        self.codes = []

    def failed(self):
        with self.db.cursor() as cur:
            cur.execute("""UPDATE gm_import_control SET enabled=false,
              reason='Import ishga tushmadi. Render Logs va Telegram sessiyasini tekshiring.'
              WHERE id=1 AND enabled AND (lease='' OR expires<=now())""")

    def seed(self, codes):
        self.codes = list(codes)
        with self.db.cursor() as cur:
            cur.execute(
                """INSERT INTO gm_import_queue(code)
                SELECT code FROM gm_films WHERE split_part(source,'/',3)='uzmovi.net'
                AND (%s OR code=ANY(%s)) ON CONFLICT DO NOTHING""",
                (not codes, list(codes)),
            )
            return cur.rowcount

    def control(self, action):
        with self.db.cursor() as cur:
            if action in ("start", "stop"):
                cur.execute(
                    """UPDATE gm_import_control SET enabled=%s, reason='' WHERE id=1""",
                    (action == "start",),
                )
            elif action == "retry":
                cur.execute("""UPDATE gm_import_queue SET state='pending', reason=''
                    WHERE state IN ('review','timeout')""")
            cur.execute(
                """SELECT enabled, reason, greatest(0,ceil(extract(epoch from wait_until-now())))::int AS delay,
                    (SELECT count(*) FROM gm_import_queue WHERE state='pending') AS pending,
                    (SELECT count(*) FROM gm_import_queue WHERE state='done') AS done,
                    (SELECT count(*) FROM gm_import_queue WHERE state IN ('review','timeout')) AS review,
                    (SELECT count(*) FROM gm_videos WHERE kind='video') AS files,
                    (SELECT code FROM gm_import_queue WHERE state='running' LIMIT 1) AS active
                    FROM gm_import_control WHERE id=1"""
            )
            return cur.fetchone()

    def claim(self):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET lease=%s, expires=now()+interval '3 minutes'
                   WHERE id=1 AND enabled AND wait_until<=now()
                   AND (lease=%s OR expires<=now()) RETURNING id""",
                (self.owner, self.owner),
            )
            if not cur.fetchone():
                return None
            cur.execute(
                """SELECT code FROM gm_import_queue WHERE state IN ('pending','running')
                         AND (%s OR code=ANY(%s))
                         ORDER BY (state='running') DESC, code::bigint LIMIT 1 FOR UPDATE""",
                (not self.codes, self.codes),
            )
            row = cur.fetchone()
            if not row:
                cur.execute(
                    "UPDATE gm_import_control SET enabled=false,reason='Navbat tugadi',expires=now() WHERE id=1"
                )
                return None
            cur.execute(
                """UPDATE gm_import_queue SET state='running',attempts=attempts+1,updated=now()
                          WHERE code=%s""",
                (row["code"],),
            )
            return row["code"]

    def check(self):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET expires=now()+interval '3 minutes'
              WHERE id=1 AND lease=%s AND enabled AND wait_until<=now() RETURNING id""",
                (self.owner,),
            )
            if not cur.fetchone():
                raise Paused

    def finish(self, code, state, reason="", wait=0, stop=False):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET expires=now(),lease='',
              wait_until=greatest(wait_until,now()+%s*interval '1 second'),
              enabled=enabled AND NOT %s,reason=%s WHERE id=1 AND lease=%s RETURNING id""",
                (wait, stop, reason, self.owner),
            )
            if cur.fetchone():
                cur.execute(
                    """UPDATE gm_import_queue SET state=%s,reason=%s,updated=now() WHERE code=%s""",
                    (state, reason, code),
                )

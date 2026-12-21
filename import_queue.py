"""Persistent state shared by the bot and its optional Render worker."""

import os
import time
import uuid


def embedded():
    return (
        bool(os.getenv("RENDER") or os.getenv("RENDER_EXTERNAL_URL"))
        and os.getenv("IMPORT_MODE", "web") == "web"
    )


SCHEMA = """
CREATE TABLE IF NOT EXISTS gm_import_control (
    id integer PRIMARY KEY CHECK (id=1),
    enabled boolean NOT NULL DEFAULT false,
    wait_until timestamptz NOT NULL DEFAULT now(),
    lease text NOT NULL DEFAULT '',
    expires timestamptz NOT NULL DEFAULT now(),
    reason text NOT NULL DEFAULT ''
);
ALTER TABLE gm_import_control
    ADD COLUMN IF NOT EXISTS next_request timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS request_gap int NOT NULL DEFAULT 20,
    ADD COLUMN IF NOT EXISTS notice_kind text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS notice_owner bigint,
    ADD COLUMN IF NOT EXISTS notice_message bigint,
    ADD COLUMN IF NOT EXISTS notice_due timestamptz NOT NULL DEFAULT now();
INSERT INTO gm_import_control(id) VALUES (1) ON CONFLICT DO NOTHING;
UPDATE gm_import_control SET notice_kind=CASE WHEN reason LIKE 'Manba cheklovi%' THEN 'source' ELSE 'telegram' END
WHERE enabled AND wait_until>now() AND notice_kind='' AND
(reason LIKE 'Manba cheklovi%' OR reason='Telegram kutish vaqti');
CREATE TABLE IF NOT EXISTS gm_import_queue (
    code text PRIMARY KEY REFERENCES gm_films(code) ON DELETE CASCADE,
    state text NOT NULL DEFAULT 'pending',
    attempts int NOT NULL DEFAULT 0,
    reason text NOT NULL DEFAULT '',
    updated timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE gm_import_queue ADD COLUMN IF NOT EXISTS completed_parts int[] NOT NULL DEFAULT '{}';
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
                    """UPDATE gm_import_control SET enabled=%s, reason=CASE WHEN wait_until>now() THEN reason ELSE '' END WHERE id=1""",
                    (action == "start",),
                )
            elif action == "retry":
                cur.execute("""UPDATE gm_import_queue SET state='pending', reason=''
                    WHERE state IN ('review','timeout')""")
            cur.execute(
                """SELECT enabled, reason, request_gap, greatest(0,ceil(extract(epoch from wait_until-now())))::int AS delay,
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

    def pace(self, manual=False):
        """Reserve one source action, shared across workers, restarts and CLI."""
        while True:
            with self.db.cursor() as cur:
                cur.execute(
                    """SELECT enabled, lease, wait_until>now() AS blocked,
                    extract(epoch FROM next_request-now()) AS remaining
                    FROM gm_import_control WHERE id=1 FOR UPDATE"""
                )
                row = cur.fetchone()
                if row["blocked"] or (manual and row["enabled"]):
                    raise Paused("Avto import yoki kutish muddati faol.")
                if not manual and (not row["enabled"] or row["lease"] != self.owner):
                    raise Paused("Import to‘xtagan")
                remaining = float(row["remaining"])
                if remaining <= 0:
                    cur.execute("""UPDATE gm_import_control
                        SET next_request=clock_timestamp()+request_gap*interval '1 second',
                        expires=CASE WHEN lease='' THEN expires ELSE now()+interval '3 minutes' END
                        WHERE id=1""")
                    return
            time.sleep(min(remaining, 30))

    def cooldown(self, seconds):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET
              notice_kind=CASE WHEN enabled THEN 'source' ELSE notice_kind END,
              notice_due=now(),
              request_gap=CASE WHEN wait_until>now() THEN request_gap ELSE least(120,request_gap*2) END,
              wait_until=greatest(wait_until,now()+%s*interval '1 second'),
              reason='Manba cheklovi · kutish muddati tugagach davom etadi' WHERE id=1""",
                (seconds,),
            )

    def completed(self, code):
        row = self.db.read(
            "SELECT completed_parts FROM gm_import_queue WHERE code=%s", (code,)
        )
        return set(row[0]["completed_parts"])

    def mark_part(self, code, episode):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_queue SET completed_parts=array_append(completed_parts,%s)
                WHERE code=%s AND NOT (%s=ANY(completed_parts)) AND state='running'
                AND EXISTS(SELECT FROM gm_import_control WHERE id=1 AND lease=%s)""",
                (episode, code, episode, self.owner),
            )

    def finish(self, code, state, reason="", wait=0, stop=False, notice=""):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET expires=now(),lease='',
              wait_until=greatest(wait_until,now()+%s*interval '1 second'),
              notice_kind=coalesce(nullif(%s,''),notice_kind),
              notice_due=CASE WHEN %s<>'' THEN now() ELSE notice_due END,
              enabled=enabled AND NOT %s,reason=CASE WHEN wait_until>now() THEN reason ELSE %s END WHERE id=1 AND lease=%s RETURNING id""",
                (wait, notice, notice, stop, reason, self.owner),
            )
            if cur.fetchone():
                cur.execute(
                    """UPDATE gm_import_queue SET state=%s,reason=%s,updated=now() WHERE code=%s""",
                    (state, reason, code),
                )

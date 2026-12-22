"""Persistent state shared by the bot and its optional Render worker."""

import os
import time
import uuid

BUTTON_GAP = 2
# Fazilat xonim va qizlari stays on the owner's selected import session.
PRIMARY_SERIES = "398"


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
    ADD COLUMN IF NOT EXISTS recheck_slot smallint,
    ADD COLUMN IF NOT EXISTS recheck_since timestamptz,
    ADD COLUMN IF NOT EXISTS source_checks jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS next_button timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS next_request timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS request_gap int NOT NULL DEFAULT 10,
    ADD COLUMN IF NOT EXISTS notice_kind text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS notice_owner bigint,
    ADD COLUMN IF NOT EXISTS notice_message bigint,
    ADD COLUMN IF NOT EXISTS notice_due timestamptz NOT NULL DEFAULT now();
ALTER TABLE gm_import_control
    ALTER COLUMN request_gap SET DEFAULT 10;
UPDATE gm_import_control
SET next_request=next_request+(10-request_gap)*interval '1 second', request_gap=10
WHERE id=1 AND request_gap<>10;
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
ALTER TABLE gm_import_queue
    ADD COLUMN IF NOT EXISTS series_end int NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS completed_parts int[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS retry_at timestamptz,
    ADD COLUMN IF NOT EXISTS runner text,
    ADD COLUMN IF NOT EXISTS slot smallint;
CREATE UNIQUE INDEX IF NOT EXISTS gm_import_one_job_per_slot
 ON gm_import_queue(runner,slot) WHERE state='running';
-- Convert only legacy guesses, preserving the original observation time.
UPDATE gm_import_control c SET
    recheck_since=wait_until-CASE WHEN notice_kind='estimate' THEN interval '3310 seconds' ELSE interval '3300 seconds' END,
    recheck_slot=(SELECT slot FROM gm_import_queue WHERE state='pending' AND slot IS NOT NULL
        AND reason IN ('Manba cheklovi','Manba javob bermadi') ORDER BY updated DESC LIMIT 1),
    wait_until=greatest(now(),wait_until-CASE WHEN notice_kind='estimate' THEN interval '3010 seconds' ELSE interval '3240 seconds' END),
    notice_due=now(), reason='Manba javobi qayta tekshiriladi'
WHERE id=1 AND notice_kind IN ('estimate','silent') AND recheck_since IS NULL AND wait_until>now();
CREATE TABLE IF NOT EXISTS gm_import_timing (
    id smallint PRIMARY KEY CHECK(id IN (1,2)),
    next_button timestamptz NOT NULL DEFAULT now(), next_request timestamptz NOT NULL DEFAULT now(),
    wait_until timestamptz NOT NULL DEFAULT now(),reason text NOT NULL DEFAULT '',
    notice_kind text NOT NULL DEFAULT '',notice_owner bigint,notice_message bigint,
    notice_due timestamptz NOT NULL DEFAULT now(),recheck_slot smallint,recheck_since timestamptz
);
INSERT INTO gm_import_timing(id) VALUES (1),(2) ON CONFLICT DO NOTHING;
-- Preserve a previously observed account-specific warning across upgrades.
WITH moved AS (
 UPDATE gm_import_timing t SET wait_until=c.wait_until,reason=c.reason,notice_kind=c.notice_kind,
 notice_owner=c.notice_owner,notice_message=c.notice_message,notice_due=c.notice_due,
 recheck_slot=c.recheck_slot,recheck_since=c.recheck_since FROM gm_import_control c
 WHERE c.id=1 AND c.recheck_slot=t.id AND c.notice_kind IN ('estimate','silent')
 AND c.wait_until>now() AND t.wait_until<=now() RETURNING t.id
)
UPDATE gm_import_control SET wait_until=now(),reason='',notice_kind='',notice_owner=NULL,
 notice_message=NULL,notice_due=now(),recheck_slot=NULL WHERE id=1 AND recheck_slot IN (SELECT id FROM moved);
CREATE INDEX IF NOT EXISTS gm_import_retry ON gm_import_queue(retry_at) WHERE retry_at IS NOT NULL;
-- Recover unanswered codes from releases that did not schedule retries.
UPDATE gm_import_queue SET retry_at=updated+interval '1 hour'
WHERE state='timeout' AND retry_at IS NULL;
"""


# Use the same playable media rule as the customer catalog. A poster, a
# document, or a queue flag cannot establish that a film is ready.
COVERAGE = """
WITH media AS (
    SELECT code, array_agg(DISTINCT episode ORDER BY episode) AS present FROM gm_videos
    WHERE kind='video' AND btrim(file_id)<>'' GROUP BY code
), coverage AS (
    SELECT f.code, f.title, m.present IS NULL AS empty, q.state, q.retry_at,
        m.present[cardinality(m.present)] AS last_present,
        CASE WHEN m.present IS NOT NULL THEN ARRAY(
            SELECT part FROM generate_series(1,greatest(q.series_end,
              m.present[cardinality(m.present)],
              (SELECT max(k::int) FROM jsonb_object_keys(f.episodes) k))) part
            WHERE NOT (part=ANY(m.present)) ORDER BY part
        ) ELSE '{}'::int[] END AS missing
    FROM gm_films f LEFT JOIN media m USING(code) LEFT JOIN gm_import_queue q USING(code)
    WHERE split_part(f.source,'/',3)='uzmovi.net'
)
"""


class Paused(Exception):
    pass


class ImportQueue:
    def __init__(self, db, *, runner=None, slot=1):
        self.db = db
        self.owner = runner or uuid.uuid4().hex
        self.slot = slot
        self.has_peer = False
        self.codes = []
        self.idle = 0
        self.probing = False

    def reserve(self, *, watch=False):
        # Acquire the process lease before opening either Telegram session.
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET lease=%s,expires=now()+interval '3 minutes'
              WHERE id=1 AND enabled AND (wait_until<=now() OR (%s AND notice_kind IN ('source','silent','estimate')))
              AND expires<=now() RETURNING id""",
                (self.owner, watch),
            )
            return bool(cur.fetchone())

    def release(self):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET expires=now(),lease=''
                WHERE id=1 AND lease=%s""",
                (self.owner,),
            )

    def peer(self):
        queue = ImportQueue(self.db, runner=self.owner, slot=2)
        self.has_peer = True
        queue.codes = self.codes
        return queue

    def failed(self):
        with self.db.cursor() as cur:
            cur.execute("""UPDATE gm_import_control SET enabled=false,
              reason='Import ishga tushmadi. Render Logs va Telegram sessiyasini tekshiring.'
              WHERE id=1 AND enabled AND (lease='' OR expires<=now())""")

    def seed(self, codes):
        self.codes = list(codes)
        with self.db.cursor() as cur:
            return self.reconcile(cur)

    def reconcile(self, cur):
        scope = (not self.codes, self.codes)
        cur.execute(
            """INSERT INTO gm_import_queue(code)
            SELECT f.code FROM gm_films f WHERE split_part(f.source,'/',3)='uzmovi.net'
            AND (%s OR f.code=ANY(%s)) AND NOT EXISTS
            (SELECT FROM gm_import_queue q WHERE q.code=f.code) ON CONFLICT DO NOTHING""",
            scope,
        )
        added = cur.rowcount
        # Recover series interrupted before tab tracking was available.
        # Keep their deadlines and prioritize them when they become eligible.
        cur.execute(
            COVERAGE
            + """
            UPDATE gm_import_queue q SET series_end=greatest(c.last_present,c.missing[cardinality(c.missing)])
            FROM coverage c WHERE c.code=q.code AND q.series_end=0
            AND cardinality(c.missing)>0 AND (%s OR q.code=ANY(%s))""",
            scope,
        )
        # Manual uploads can fill pending jobs while the importer is offline.
        # Never take a running code away from the account collecting its qualities.
        cur.execute(
            COVERAGE
            + """
            UPDATE gm_import_queue q SET state='done',reason='',retry_at=NULL,
                updated=now(),runner=NULL,slot=NULL
            FROM coverage c WHERE c.code=q.code AND q.state IN ('pending','timeout','review')
                AND NOT c.empty AND cardinality(c.missing)=0
                AND (%s OR q.code=ANY(%s))""",
            scope,
        )
        cur.execute(
            COVERAGE
            + """
            UPDATE gm_import_queue q SET state='pending',reason='',retry_at=NULL
            FROM coverage c WHERE c.code=q.code AND q.state='done'
            AND (c.empty OR cardinality(c.missing)>0)
            AND (%s OR q.code=ANY(%s))""",
            scope,
        )
        return added + cur.rowcount

    def gaps(self, offset=0, limit=11):
        return self.db.read(
            COVERAGE
            + """
            SELECT code, title, empty, missing, state, retry_at FROM coverage
            WHERE empty OR cardinality(missing)>0
            ORDER BY (state IN ('timeout','review')) DESC NULLS LAST,code::bigint,code
            LIMIT %s OFFSET %s""",
            (limit, offset),
        )

    def control(self, action):
        with self.db.cursor() as cur:
            if action in ("start", "stop"):
                cur.execute(
                    """UPDATE gm_import_control SET enabled=%s, reason=CASE WHEN wait_until>now() THEN reason ELSE '' END WHERE id=1""",
                    (action == "start",),
                )
            elif action == "retry":
                cur.execute("""UPDATE gm_import_queue SET state='pending', reason='',retry_at=NULL
                    WHERE state IN ('review','timeout')""")
            cur.execute(
                COVERAGE
                + """SELECT enabled, reason, request_gap, source_checks,notice_kind,recheck_slot,
                    greatest(0,ceil(extract(epoch from wait_until-now())))::int AS delay,
                    (SELECT json_object_agg(id,greatest(0,ceil(extract(epoch from wait_until-now())))::int)
                    FROM gm_import_timing) AS slot_waits,
                    (SELECT count(*) FROM gm_import_queue WHERE state='pending') AS pending,
                    (SELECT count(*) FROM coverage WHERE state='done' AND NOT empty AND cardinality(missing)=0) AS done,
                    (SELECT count(*) FROM coverage WHERE empty) AS empty,
                    (SELECT count(*) FROM coverage WHERE cardinality(missing)>0) AS partial,
                    (SELECT count(*) FROM coverage WHERE retry_at IS NOT NULL) AS scheduled,
                    (SELECT count(*) FROM gm_import_queue WHERE state IN ('review','timeout') AND retry_at IS NULL) AS review,
                    (SELECT count(*) FROM gm_videos WHERE kind='video' AND btrim(file_id)<>'') AS files,
                    (SELECT string_agg(coalesce(slot::text,'?')||' → '||code, ', ' ORDER BY slot)
                      FROM gm_import_queue WHERE state='running') AS active
                    FROM gm_import_control WHERE id=1"""
            )
            return cur.fetchone()

    @staticmethod
    def playable(cur, code):
        cur.execute(
            COVERAGE
            + """SELECT code FROM coverage WHERE code=%s
            AND NOT empty AND cardinality(missing)=0""",
            (code,),
        )
        return bool(cur.fetchone())

    def claim(self):
        self.idle = 0
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET lease=%s, expires=now()+interval '3 minutes'
                   WHERE id=1 AND enabled AND wait_until<=now()
                   AND (lease=%s OR expires<=now()) RETURNING id,
                   (SELECT recheck_slot FROM gm_import_timing WHERE id=%s) AS probe,
                   (SELECT wait_until>now() OR notice_kind<>'' FROM gm_import_timing WHERE id=%s) AS waiting""",
                (self.owner, self.owner, self.slot, self.slot),
            )
            control = cur.fetchone()
            if not control:
                return None
            if control["waiting"]:
                return None
            self.probing = control["probe"] == self.slot
            scope = (not self.codes, self.codes)
            # A partly collected series keeps its slot even during a local retry.
            # The other account remains free to work under the shared source limit.
            cur.execute(
                """SELECT q.code,
                greatest(0,ceil(extract(epoch from q.retry_at-now())))::int AS delay
                FROM gm_import_queue q
                WHERE q.slot=%s AND q.series_end>1 AND q.state<>'done'
                  AND (%s OR q.code=ANY(%s))
                  AND EXISTS(SELECT FROM gm_videos v WHERE v.code=q.code
                             AND v.kind='video' AND btrim(v.file_id)<>'')
                ORDER BY (q.code=%s) DESC, q.updated DESC LIMIT 1 FOR UPDATE""",
                (self.slot, *scope, PRIMARY_SERIES),
            )
            active = cur.fetchone()
            if active:
                if self.playable(cur, active["code"]):
                    cur.execute(
                        """UPDATE gm_import_queue SET state='done',runner=NULL,
                        slot=NULL,retry_at=NULL,reason='',updated=now() WHERE code=%s""",
                        (active["code"],),
                    )
                elif active["delay"]:
                    self.idle = min(30, active["delay"])
                    return None
                else:
                    cur.execute(
                        """UPDATE gm_import_queue SET state='pending',retry_at=NULL
                        WHERE code=%s AND state IN ('review','timeout')""",
                        (active["code"],),
                    )
                    scope = (False, [active["code"]])
            # Lock a candidate before checking for videos added since seed().
            while True:
                cur.execute(
                    """SELECT code FROM gm_import_queue WHERE
                             (state='pending' OR (state='running' AND runner IS DISTINCT FROM %s) OR
                              (state IN ('review','timeout') AND retry_at<=now()))
                             AND (%s OR code=ANY(%s))
                             AND (slot IS NULL OR slot=%s)
                             AND (%s=1 OR code<>%s)
                             ORDER BY (code=%s) DESC, (state='running') DESC, (slot IS NOT NULL) DESC,
                               (series_end>0) DESC, code::bigint,code LIMIT 1 FOR UPDATE""",
                    (
                        self.owner,
                        *scope,
                        self.slot,
                        self.slot,
                        PRIMARY_SERIES,
                        PRIMARY_SERIES,
                    ),
                )
                row = cur.fetchone()
                if not row or not self.playable(cur, row["code"]):
                    break
                cur.execute(
                    """UPDATE gm_import_queue SET state='done',reason='',updated=now(),
                    retry_at=NULL,runner=NULL,slot=NULL WHERE code=%s""",
                    (row["code"],),
                )
            if not row:
                # Only the primary can conclude that all eligible jobs are done.
                # Its reserved series is deliberately invisible to the peer.
                if self.slot == 2:
                    self.idle = 3
                    return None
                cur.execute(
                    """SELECT 1 FROM gm_import_queue WHERE slot=2
                    AND (state IN ('pending','running') OR
                         (state IN ('review','timeout') AND retry_at<=now()))
                    AND (%s OR code=ANY(%s)) LIMIT 1""",
                    scope,
                )
                if cur.fetchone():
                    if self.has_peer:
                        self.idle = 3
                    else:
                        cur.execute(
                            """UPDATE gm_import_control SET enabled=false,
                            reason='2-hisobning tugallanmagan kodlari bor. Hisobni qayta ulang.'
                            WHERE id=1 AND lease=%s""",
                            (self.owner,),
                        )
                    return None
                # Check again for new titles and stale 'done' flags before ending.
                added = self.reconcile(cur)
                cur.execute(
                    """SELECT count(*) AS unresolved,
                    ceil(extract(epoch FROM min(retry_at)-now())) AS delay
                    FROM gm_import_queue WHERE state IN ('review','timeout')
                    AND (%s OR code=ANY(%s))""",
                    scope,
                )
                remaining = cur.fetchone()
                if added or remaining["delay"] is not None:
                    self.idle = 1 if added else max(1, min(60, int(remaining["delay"])))
                    reason = (
                        "Navbat yangilandi"
                        if added
                        else "Qayta urinish vaqti kutilmoqda"
                    )
                elif remaining["unresolved"]:
                    reason = "Tekshirilishi kerak bo‘lgan kodlar qoldi"
                else:
                    reason = "Navbatdagi barcha kodlar tekshirildi"
                cur.execute(
                    """UPDATE gm_import_control SET enabled=%s,reason=%s,
                    expires=now()+interval '3 minutes' WHERE id=1""",
                    (bool(self.idle), reason),
                )
                return None
            cur.execute(
                """UPDATE gm_import_queue SET state='running',runner=%s,slot=%s,retry_at=NULL,attempts=attempts+1,updated=now()
                          WHERE code=%s""",
                (self.owner, self.slot, row["code"]),
            )
            return row["code"]

    def check(self, code=None):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET expires=now()+interval '3 minutes'
              WHERE id=1 AND lease=%s AND enabled AND wait_until<=now()
              AND NOT EXISTS(SELECT FROM gm_import_timing WHERE id=%s AND wait_until>now())
              AND (%s::text IS NULL OR EXISTS(SELECT FROM gm_import_queue
                WHERE code=%s AND state='running' AND runner=%s AND slot=%s)) RETURNING id""",
                (self.owner, self.slot, code, code, self.owner, self.slot),
            )
            if not cur.fetchone():
                raise Paused

    def pace(self, manual=False, *, button=False):
        """Reserve the next action on this account only, including after restarts."""
        while True:
            with self.db.cursor() as cur:
                cur.execute(
                    """SELECT c.enabled,c.lease,c.request_gap,
                    greatest(t.wait_until,c.wait_until)>now() AS blocked,
                    extract(epoch FROM (CASE WHEN %s THEN t.next_button ELSE t.next_request END)-clock_timestamp()) AS remaining
                    FROM gm_import_timing t CROSS JOIN gm_import_control c WHERE c.id=1 AND t.id=%s FOR UPDATE OF t""",
                    (button, self.slot),
                )
                row = cur.fetchone()
                if row["blocked"] or (manual and row["enabled"]):
                    raise Paused("Avto import yoki kutish muddati faol.")
                if not manual and (not row["enabled"] or row["lease"] != self.owner):
                    raise Paused("Import to‘xtagan")
                remaining = float(row["remaining"])
                if remaining <= 0:
                    cur.execute(
                        """UPDATE gm_import_timing
                        SET next_request=CASE WHEN %s THEN next_request ELSE clock_timestamp()+%s*interval '1 second' END,
                        next_button=CASE WHEN %s THEN clock_timestamp()+%s*interval '1 second' ELSE next_button END
                        WHERE id=%s""",
                        (button, row["request_gap"], button, BUTTON_GAP, self.slot),
                    )
                    return
            time.sleep(min(remaining, 30))

    def watch_state(self):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_control SET expires=now()+interval '3 minutes'
                FROM gm_import_timing t WHERE gm_import_control.id=1 AND lease=%s AND enabled AND t.id=%s
                RETURNING t.notice_kind, greatest(0,ceil(extract(epoch FROM t.wait_until-now())))::int AS delay""",
                (self.owner, self.slot),
            )
            return cur.fetchone()

    def confirm_video(self, timestamp, *, watching=False):
        if not watching and not self.probing:
            return
        with self.db.cursor() as cur:
            if watching:
                cur.execute(
                    """UPDATE gm_import_control SET source_checks=source_checks ||
                    jsonb_build_object(%s::text,to_char(now() AT TIME ZONE 'Asia/Tashkent','DD.MM HH24:MI:SS'))
                    WHERE id=1 AND lease=%s""",
                    (self.slot, self.owner),
                )
                if not timestamp:
                    return
            cur.execute(
                """UPDATE gm_import_timing SET wait_until=least(wait_until,now()),
                recheck_slot=NULL,notice_due=now(),reason=''
                WHERE EXISTS(SELECT FROM gm_import_control WHERE id=1 AND enabled AND lease=%s) AND recheck_slot=%s AND id=recheck_slot
                AND notice_kind IN ('estimate','silent','') AND recheck_since<to_timestamp(%s)
                AND (notice_kind<>'' OR wait_until<=now())""",
                (self.owner, self.slot, timestamp),
            )
        self.probing = False

    def cooldown(self, seconds, *, silent=False, estimated=False, telegram=False):
        kind = (
            "telegram"
            if telegram
            else "silent"
            if silent
            else "estimate"
            if estimated
            else "source"
        )
        reason = {
            "telegram": "Telegram kutish vaqti",
            "silent": "Javob kelmadi · limit tasdiqlanmadi",
            "estimate": "Manba limit muddatini bermadi · qayta tekshiruv",
            "source": "Manba cheklovi · kutish muddati tugagach davom etadi",
        }[kind]
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_timing SET
              notice_kind=%s,notice_due=now(),
              recheck_slot=%s,recheck_since=now(),
              notice_message=CASE WHEN wait_until<=now() OR notice_kind='' THEN NULL ELSE notice_message END,
              wait_until=CASE WHEN %s='source' AND notice_kind IN ('silent','estimate')
                THEN now()+%s*interval '1 second' ELSE greatest(wait_until,now()+%s*interval '1 second') END,
              reason=%s WHERE id=%s AND EXISTS(SELECT FROM gm_import_control WHERE id=1 AND (lease=%s OR NOT enabled)) AND
              (wait_until<=now() OR %s='telegram' OR
              (%s='source' AND notice_kind IN ('silent','estimate')) OR
              (%s='estimate' AND notice_kind='silent') OR
              (%s='source' AND notice_kind='source' AND now()+%s*interval '1 second'>wait_until+interval '2 seconds'))""",
                (
                    kind,
                    self.slot if silent or estimated else None,
                    kind,
                    seconds,
                    seconds,
                    reason,
                    self.slot,
                    self.owner,
                    kind,
                    kind,
                    kind,
                    kind,
                    seconds,
                ),
            )

    def series_end(self, code):
        return self.db.read(
            "SELECT series_end FROM gm_import_queue WHERE code=%s", (code,)
        )[0]["series_end"]

    def remember_page(self, code, end):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_import_queue SET series_end=greatest(series_end,%s)
                WHERE code=%s AND state='running' AND runner=%s AND slot=%s""",
                (end, code, self.owner, self.slot),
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
                AND runner=%s AND slot=%s
                AND EXISTS(SELECT FROM gm_import_control WHERE id=1 AND lease=%s)""",
                (episode, code, episode, self.owner, self.slot, self.owner),
            )

    def finish(self, code, state, reason="", wait=0, stop=False, notice=""):
        if wait:
            self.cooldown(wait, telegram=True)
            wait, notice = 0, ""
        with self.db.cursor() as cur:
            if state == "done" and not self.playable(cur, code):
                state, reason = "review", "Video yoki qism bazada tasdiqlanmadi"
            cur.execute(
                """UPDATE gm_import_control SET expires=now()+interval '3 minutes',
              wait_until=greatest(wait_until,now()+%s*interval '1 second'),
              notice_kind=coalesce(nullif(%s,''),notice_kind),
              notice_message=CASE WHEN %s<>'' AND (wait_until<=now() OR notice_kind='') THEN NULL ELSE notice_message END,
              notice_due=CASE WHEN %s<>'' THEN now() ELSE notice_due END,
              enabled=enabled AND NOT %s,reason=CASE WHEN wait_until>now() THEN reason ELSE %s END WHERE id=1 AND lease=%s
              AND EXISTS (SELECT FROM gm_import_queue WHERE code=%s AND state='running'
                          AND runner=%s AND slot=%s) RETURNING id""",
                (
                    wait,
                    notice,
                    notice,
                    notice,
                    stop,
                    reason,
                    self.owner,
                    code,
                    self.owner,
                    self.slot,
                ),
            )
            if cur.fetchone():
                cur.execute(
                    """UPDATE gm_import_queue SET state=%s,reason=%s,updated=now(),
                          slot=CASE WHEN %s='done' THEN NULL ELSE slot END,runner=NULL,
                          retry_at=CASE WHEN %s THEN now()+CASE
                              WHEN series_end>1 AND EXISTS (
                                  SELECT FROM gm_videos v WHERE v.code=gm_import_queue.code
                                  AND v.kind='video' AND btrim(v.file_id)<>''
                              ) THEN CASE WHEN %s LIKE 'Qism menyusi eskirdi%%' THEN interval '2 minutes' ELSE interval '10 minutes' END
                              WHEN attempts<=1 THEN interval '1 hour'
                              WHEN attempts=2 THEN interval '6 hours'
                              ELSE interval '1 day' END END
                          WHERE code=%s""",
                    (
                        state,
                        reason,
                        state,
                        state in ("timeout", "review") and not stop,
                        reason,
                        code,
                    ),
                )
                return state
            return None

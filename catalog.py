"""Shared Neon store. Only the server can read Telegram file identifiers."""

import os
import re
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import Json, RealDictCursor, execute_values
from psycopg2.pool import ThreadedConnectionPool

from access import SCHEMA as ACCESS_SCHEMA
from access import load_staff
from broadcast import SCHEMA as BROADCAST_SCHEMA
from direct_state import DIRECT_SCHEMA
from import_queue import SCHEMA as IMPORT_SCHEMA

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", interpolate=False)
SCHEMA = """
CREATE TABLE IF NOT EXISTS gm_films (
 code text PRIMARY KEY CHECK (code ~ '^[0-9]{1,12}$'),
 title text NOT NULL, search text NOT NULL,
 poster text NOT NULL DEFAULT '', banner text NOT NULL DEFAULT '',
 source text NOT NULL DEFAULT '', holiday boolean NOT NULL DEFAULT false,
 info jsonb NOT NULL DEFAULT '{}', episodes jsonb NOT NULL DEFAULT '{}',
 added timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS gm_videos (
 code text REFERENCES gm_films ON DELETE CASCADE,
 episode int NOT NULL CHECK(episode>=1), quality int NOT NULL,
 kind text NOT NULL CHECK(kind IN ('video','document')), file_id text NOT NULL,
 PRIMARY KEY(code,episode,quality)
);
CREATE INDEX IF NOT EXISTS gm_films_sort ON gm_films ((code::bigint) DESC);
CREATE INDEX IF NOT EXISTS gm_films_search ON gm_films(search);
CREATE TABLE IF NOT EXISTS gm_genres (
 genre text NOT NULL,code text REFERENCES gm_films(code) ON DELETE CASCADE,
 PRIMARY KEY(genre,code));
CREATE TABLE IF NOT EXISTS gm_rank (
 position int PRIMARY KEY, code text REFERENCES gm_films(code) ON DELETE CASCADE,
 updated timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS gm_rank_code ON gm_rank(code);
CREATE TABLE IF NOT EXISTS gm_upload_questions (
  chat_id bigint NOT NULL, prompt_id bigint NOT NULL, video_id bigint NOT NULL,
  draft jsonb NOT NULL, expires timestamptz NOT NULL DEFAULT now()+interval '24 hours',
  PRIMARY KEY(chat_id,prompt_id), UNIQUE(chat_id,video_id)
);
CREATE INDEX IF NOT EXISTS gm_upload_expiry ON gm_upload_questions(expires);
CREATE TABLE IF NOT EXISTS gm_watched (
  chat_id bigint NOT NULL,
  code text NOT NULL REFERENCES gm_films(code) ON DELETE CASCADE,
  episodes integer[] NOT NULL DEFAULT '{}',
  updated timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(chat_id, code)
);
"""
GENRE_NAMES = {"india": "Hind kinolari", "horror": "Qo‘rqinchli", "comedy": "Komediya"}


def resolve_code(code):
    return "6012" if code == "3" else code


FIELDS = """f.code,title,poster,banner,holiday,info,source,
 greatest(jsonb_array_length(jsonb_path_query_array(episodes,'$.*')),
   (SELECT CASE WHEN max(v.episode)>1 THEN count(DISTINCT v.episode) ELSE 0 END
     FROM gm_videos v WHERE v.code=f.code AND v.kind='video' AND btrim(v.file_id)<>'')) AS parts,
 EXISTS(SELECT FROM gm_videos v WHERE v.code=f.code AND v.kind='video' AND btrim(v.file_id)<>'') AS ready"""


def normalize(s):
    return " ".join(re.sub(r"['‘’ʻʼ`´-]", "", s.casefold()).split())


def valid_code(s):
    return isinstance(s, str) and s.isascii() and s.isdigit() and len(s) <= 12


class Store:
    def __init__(self):
        self.pool = ThreadedConnectionPool(
            1, 7, os.environ["DATABASE_URL"], connect_timeout=10
        )
        self.slots = threading.BoundedSemaphore(7)
        self.recent = OrderedDict()
        self.lock = threading.Lock()
        self.revision = 0
        with self.cursor() as cur:
            cur.execute(
                SCHEMA + IMPORT_SCHEMA + ACCESS_SCHEMA + BROADCAST_SCHEMA + DIRECT_SCHEMA
            )
        self.staff = (
            load_staff(self) if os.getenv("OWNER_ID") or os.getenv("ADMIN_ID") else None
        )
        self.wake_import = None
        self.wake_direct = None
        self.wake_broadcast = None

    @contextmanager
    def cursor(self, readonly=False):
        with self.slots:
            conn = self.pool.getconn()
            try:
                if readonly:
                    # A single SELECT does not need a network trip for BEGIN and COMMIT.
                    conn.autocommit = True
                    with conn.cursor(cursor_factory=RealDictCursor) as cur:
                        yield cur
                else:
                    with conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
                        yield cur
            finally:
                if readonly and not conn.closed:
                    conn.autocommit = False
                self.pool.putconn(conn, close=bool(conn.closed))

    def read(self, sql, params=()):
        for attempt in range(2):
            try:
                with self.cursor(readonly=True) as cur:
                    cur.execute(sql, params)
                    return cur.fetchall()
            except (psycopg2.InterfaceError, psycopg2.OperationalError):
                if attempt:
                    raise

    def sync(self, films):
        rows = [
            (
                code,
                d["title"],
                normalize(d["title"]),
                d.get("poster", ""),
                d.get("banner", ""),
                d["source"],
                d.get("holiday", False),
                Json(d.get("episodes", {})),
                Json(d.get("info", {})),
            )
            for code, d in films.items()
        ]
        if not rows:
            return
        with self.cursor() as cur:
            execute_values(
                cur,
                """INSERT INTO gm_films AS f
                (code,title,search,poster,banner,source,holiday,episodes,info) VALUES %s
                ON CONFLICT(code) DO UPDATE SET
                source=excluded.source,
                title=CASE WHEN excluded.poster='' OR f.info ? 'facts' THEN f.title ELSE excluded.title END,
                search=CASE WHEN excluded.poster='' OR f.info ? 'facts' THEN f.search ELSE excluded.search END,
                poster=coalesce(nullif(excluded.poster,''),f.poster),
                banner=coalesce(nullif(excluded.banner,''),f.banner),
                holiday=f.holiday OR excluded.holiday,
                episodes=CASE WHEN excluded.episodes='{}' THEN f.episodes ELSE excluded.episodes END,
                info=excluded.info || f.info WHERE f.source<>''""",
                rows,
                page_size=1500,
            )

    def _listing(self, category="all", query="", start=0, limit=24, genre=""):
        if genre and genre not in GENRE_NAMES:
            raise ValueError("Janr topilmadi")
        query = resolve_code(query)
        filters = {
            "popular": "true",
            "all": "true",
            "winter": "holiday",
            "series": "episodes<>'{}' OR EXISTS "
            "(SELECT FROM gm_videos v WHERE v.code=f.code AND v.kind='video' AND btrim(v.file_id)<>'' AND episode>1)",
            "movies": "episodes='{}' AND NOT EXISTS "
            "(SELECT FROM gm_videos v WHERE v.code=f.code AND v.kind='video' AND btrim(v.file_id)<>'' AND episode>1)",
            "featured": "(banner<>'' OR poster<>'')",
            "ready": "EXISTS (SELECT FROM gm_videos v WHERE v.code=f.code AND v.kind='video' AND btrim(v.file_id)<>'')",
            "random": "EXISTS (SELECT FROM gm_videos v WHERE v.code=f.code AND v.kind='video' AND btrim(v.file_id)<>'')",
        }
        order = "(source='') DESC, (poster<>'') DESC, f.code::bigint DESC"
        if category == "all" and not query and not genre:
            order = "f.code::bigint ASC, f.code ASC"
        elif category == "ready":
            order = "f.code::bigint DESC, f.code DESC"
        elif category == "random":
            order = "random()"
        if category == "featured":
            order = "holiday DESC, f.code::bigint DESC"
        join = ""
        rank = "NULL::int"
        values = [category]
        if category == "popular":
            join = " JOIN gm_rank r ON r.code=f.code"
            rank = "r.position"
            order = "r.position ASC"
        if genre:
            join += " JOIN gm_genres g ON g.code=f.code AND g.genre=%s"
            values.append(genre)
        total = (
            "count(*) OVER()" if category == "ready" and not start else "NULL::bigint"
        )
        return (
            f"""SELECT %s::text AS section, {rank} AS rank, {total} AS total,
                   (SELECT max(quality) FROM gm_videos WHERE code=f.code AND kind='video' AND btrim(file_id)<>'') AS best,
                   {FIELDS} FROM gm_films f {join} WHERE ({filters[category]})
                   AND EXISTS (SELECT FROM gm_videos available WHERE available.code=f.code
                               AND available.kind='video' AND btrim(available.file_id)<>'')
                   AND (strpos(search,%s)>0 OR f.code=%s)
                   ORDER BY (f.code=%s) DESC,{order} LIMIT %s OFFSET %s""",
            (*values, normalize(query), query, query, limit, start),
        )

    def list(self, category="all", query="", start=0, limit=24, genre=""):
        return self.read(*self._listing(category, query, start, limit, genre))

    def home(self):
        result = {k: [] for k in ("featured", "popular", "ready")}
        statements, values = [], []
        for name in result:
            sql, params = self._listing(name, limit=24 if name == "ready" else 12)
            statements.append("(" + sql + ")")
            values.extend(params)
        for row in self.read(" UNION ALL ".join(statements), values):
            result[row["section"]].append(row)
        return result

    def code_for_title(self, name):
        rows = self.read("SELECT code FROM gm_films WHERE search=%s LIMIT 2", (name,))
        return rows[0]["code"] if len(rows) == 1 else None

    def get(self, code):
        code = resolve_code(code)
        with self.lock:
            revision = self.revision
            entry = self.recent.get(code)
            if entry and time.monotonic() < entry[0]:
                self.recent.move_to_end(code)
                return entry[1]
        rows = self.read(
            f"""SELECT {FIELDS},episodes, coalesce((SELECT jsonb_agg(
                  jsonb_build_array(episode,quality,kind,file_id) ORDER BY episode,quality DESC)
                  FROM gm_videos WHERE code=f.code AND kind='video' AND btrim(file_id)<>''),'[]') AS files
                  FROM gm_films f WHERE code=%s""",
            (code,),
        )
        if rows:
            film = rows[0]
            files = film.pop("files")
            film["versions"] = [r[:2] for r in files]
            film["_media"] = {
                (ep, q): {"kind": kind, "file_id": fid} for ep, q, kind, fid in files
            }
            with self.lock:
                if self.revision != revision:
                    return film
                self.recent[code] = (time.monotonic() + 25, film)
                if len(self.recent) > 256:
                    self.recent.popitem(last=False)
            return film

    def invalidate(self, code):
        with self.lock:
            self.revision += 1
            self.recent.pop(code, None)

    def media(self, code, episode, quality):
        rows = self.read(
            """SELECT title,kind,file_id,v.quality FROM gm_films f JOIN gm_videos v USING(code)
           WHERE f.code=%s AND episode=%s AND quality=%s AND kind='video' AND btrim(file_id)<>''""",
            (code, episode, quality),
        )
        return rows[0] if rows else None

    @staticmethod
    def duplicate_part(cur, code, part, file_id):
        # Serialize manual and forwarded uploads for this title. A running
        # import can still supply genuinely different qualities of a part.
        cur.execute(
            "SELECT title,episodes FROM gm_films WHERE code=%s FOR UPDATE", (code,)
        )
        film = cur.fetchone()
        if not film:
            return None
        cur.execute(
            """SELECT episode,file_id FROM gm_videos WHERE code=%s
            AND kind='video' AND btrim(file_id)<>'' AND episode=%s""",
            (code, part),
        )
        rows = cur.fetchall()
        if not rows:
            return None
        if any(r["file_id"] == file_id for r in rows):
            return film["title"]
        if part == 1 and not film["episodes"]:
            cur.execute(
                "SELECT 1 FROM gm_videos WHERE code=%s AND episode>1 LIMIT 1", (code,)
            )
            if not cur.fetchone():
                return None
        cur.execute(
            """SELECT 1 FROM gm_import_queue q JOIN gm_import_control c ON q.runner=c.lease
            WHERE q.code=%s AND q.state='running' AND c.enabled AND c.expires>now()""",
            (code,),
        )
        return None if cur.fetchone() else film["title"]

    def attach_video(self, code, part, quality, file_id):
        """Attach an existing Telegram video without modifying catalog metadata."""
        if not file_id:
            raise ValueError("Telegram video ID topilmadi")
        with self.cursor() as cur:
            duplicate = self.duplicate_part(cur, code, part, file_id)
            if duplicate:
                return "exists", duplicate
            cur.execute(
                """WITH inserted AS (
                     INSERT INTO gm_videos(code,episode,quality,kind,file_id)
                     SELECT code,%s,%s,'video',%s FROM gm_films WHERE code=%s
                     ON CONFLICT (code,episode,quality) DO UPDATE
                     SET kind='video',file_id=excluded.file_id
                     WHERE gm_videos.kind='document' OR btrim(gm_videos.file_id)='' RETURNING code
                   )
                   SELECT title, EXISTS (SELECT FROM inserted) AS added
                   FROM gm_films WHERE code=%s""",
                (part, quality, file_id, code, code),
            )
            row = cur.fetchone()
        if not row:
            return "missing", ""
        if row["added"]:
            self.invalidate(code)
        return ("added" if row["added"] else "exists"), row["title"]

    def fill_video_info(self, code, info):
        """Fill only gaps. Existing catalog metadata takes precedence."""
        with self.cursor() as cur:
            cur.execute(
                "SELECT info,source FROM gm_films WHERE code=%s FOR UPDATE", (code,)
            )
            row = cur.fetchone()
            if not row:
                return
            merged = dict(row["info"])
            for k, v in info.items():
                if k == "facts":
                    # Keep lazy enrichment available until the full page is loaded.
                    field = (
                        "caption_facts"
                        if row["source"] and not merged.get("facts")
                        else "facts"
                    )
                    merged[field] = {
                        **v,
                        **{x: y for x, y in merged.get(field, {}).items() if y},
                    }
                elif v and not merged.get(k):
                    merged[k] = v
            if merged != row["info"]:
                cur.execute(
                    "UPDATE gm_films SET info=%s WHERE code=%s", (Json(merged), code)
                )
            genres = {normalize(s) for s in merged.get("genres", [])}
            facts = merged.get("facts") or merged.get("caption_facts", {})
            categories = {
                "horror": bool(genres & {"qorqinchli", "ujas", "horror"}),
                "comedy": bool(genres & {"komediya", "comedy"}),
                "india": "hindiston" in normalize(facts.get("Davlati", "")),
            }
            for genre, matched in categories.items():
                if matched:
                    cur.execute(
                        "INSERT INTO gm_genres(genre,code) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                        (genre, code),
                    )
        self.invalidate(code)

    def save_question(self, chat, prompt, video, draft):
        with self.cursor() as cur:
            cur.execute("DELETE FROM gm_upload_questions WHERE expires<=now()")
            cur.execute(
                """INSERT INTO gm_upload_questions(chat_id,prompt_id,video_id,draft)
                VALUES (%s,%s,%s,%s) ON CONFLICT(chat_id,video_id) DO UPDATE
                SET prompt_id=excluded.prompt_id,draft=excluded.draft,expires=excluded.expires""",
                (chat, prompt, video, Json(draft)),
            )

    def take_question(self, chat, prompt):
        with self.cursor() as cur:
            cur.execute(
                """DELETE FROM gm_upload_questions WHERE chat_id=%s AND prompt_id=%s
                       AND expires>now() RETURNING video_id,draft""",
                (chat, prompt),
            )
            return cur.fetchone()

    def drop_question(self, chat, video):
        with self.cursor() as cur:
            cur.execute(
                "DELETE FROM gm_upload_questions WHERE chat_id=%s AND video_id=%s",
                (chat, video),
            )

    def upload(self, code, title, part, quality, kind, file_id, poster="", about=""):
        if kind != "video" or not file_id:
            raise ValueError("Telegram videosi kerak")
        with self.cursor() as cur:
            cur.execute(
                """INSERT INTO gm_films(code,title,search,poster,info)
                  VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (
                    code,
                    title,
                    normalize(title),
                    poster,
                    Json({"about": about} if about else {}),
                ),
            )
            cur.execute(
                """SELECT title,search FROM gm_films WHERE code=%s FOR UPDATE""",
                (code,),
            )
            film = cur.fetchone()
            if title != "-" and normalize(title) != film["search"]:
                return "mismatch", film["title"]
            duplicate = self.duplicate_part(cur, code, part, file_id)
            if duplicate:
                return "exists", duplicate
            cur.execute(
                """INSERT INTO gm_videos VALUES(%s,%s,%s,%s,%s)
                      ON CONFLICT (code,episode,quality) DO UPDATE
                      SET kind='video',file_id=excluded.file_id
                      WHERE gm_videos.kind='document' OR btrim(gm_videos.file_id)='' RETURNING quality""",
                (code, part, quality, kind, file_id),
            )
            if not cur.fetchone():
                return "exists", film["title"]
            if poster or about:
                cur.execute(
                    """UPDATE gm_films SET poster=coalesce(nullif(%s,''),poster),
                           info=info || %s WHERE code=%s""",
                    (poster, Json({"about": about} if about else {}), code),
                )
        self.invalidate(code)
        return "added", film["title"]

    def delete(self, code):
        with self.cursor() as cur:
            cur.execute("DELETE FROM gm_videos WHERE code=%s", (code,))
            count = cur.rowcount
            cur.execute("DELETE FROM gm_films WHERE code=%s AND source=''", (code,))
        self.invalidate(code)
        return count

    def counts(self):
        return self.read("""SELECT count(*) AS total, count(nullif(poster,'')) AS posters,
            count(nullif(episodes,'{}')) AS series, (select count(distinct code) from gm_videos where kind='video' and btrim(file_id)<>'') AS ready,
            (select count(*) from gm_videos where kind='video' and btrim(file_id)<>'') AS files
            FROM gm_films""")[0]

    def watched(self, chat_id, code):
        rows = self.read(
            "SELECT episodes FROM gm_watched WHERE chat_id=%s AND code=%s",
            (int(chat_id), str(code)),
        )
        return set(rows[0]["episodes"]) if rows else set()

    def mark_watched(self, chat_id, code, episode):
        with self.cursor() as cur:
            cur.execute(
                """INSERT INTO gm_watched(chat_id,code,episodes) VALUES(%s,%s,%s)
                   ON CONFLICT (chat_id,code) DO UPDATE SET
                     episodes=array(SELECT DISTINCT unnest(gm_watched.episodes || EXCLUDED.episodes) ORDER BY 1),
                     updated=now()
                   RETURNING episodes""",
                (int(chat_id), str(code), [int(episode)]),
            )
            row = cur.fetchone()
            return set(row["episodes"]) if row else {int(episode)}

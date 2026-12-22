"""Independent 3rd-account kinolar.tv direct stream uploader (low RAM, 0 disk).

Completely isolated from @Zakirovs_ai (accounts 1 & 2): uses its own Telegram
session (gm_import_tertiary), its own control/queue tables (gm_direct_*), its
own film source host (kinolar.tv), and separate 5-digit+ code range (>= 50001).
"""

import asyncio
import io
import os
import queue as pyqueue
import re
import threading
import time
import uuid

import requests
from bs4 import BeautifulSoup
from psycopg2.extras import Json
from telethon import errors, functions, helpers, types
from telethon.sessions import StringSession
from telethon.sync import TelegramClient
from telethon.tl.types import DocumentAttributeVideo

from access import credentials, tertiary
from catalog import Store, normalize
from direct_state import DIRECT_SCHEMA, direct_control, direct_status
from telegram_api import Telegram

__all__ = ["DIRECT_SCHEMA", "direct_control", "direct_status"]

SITE = "https://kinolar.tv"
SITEMAP = SITE + "/sitemap-load.xml"
DETAIL_RE = re.compile(r"^https://kinolar\.tv/load/[^/]+/[^/]+/\d+-1-0-(\d+)$")
MP4_RE = re.compile(r"https://[a-zA-Z0-9._:/%-]+\.mp4")
MAX_BYTES = 2_000_000_000
MIN_BYTES = 10_000_000
QUALITIES = (480, 720)
SCAN_INTERVAL = 3600 * 3
UA = "Mozilla/5.0"


def clean_title(raw):
    text = " ".join((raw or "").split())
    text = re.split(
        r"\s+(?:uzbek\s+tilida|o['‘’ʻ]?zbek\s+tilida|tarjima\s+kino|yangi\s+turk\s+serial|kino\s+skachat|multfilm\s+skachat|skachat\b)",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    text = re.sub(
        r"\s+(?:19|20)\d{2}\s*(?:kino|multfilm|serial|hd|fhd|4k)?\s*$",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\s+(?:4k|fhd|hd|1080p|720p|480p)\s*$", "", text, flags=re.IGNORECASE)
    return text.strip(" ·|/-–—")


def parse_duration(raw):
    s = (raw or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{1,2}):(\d{1,2})", s)
    if m:
        return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
    m = re.fullmatch(r"(\d{1,2}):(\d{1,2})", s)
    if m:
        return int(m[1]) * 60 + int(m[2])
    h = re.search(r"(\d+)\s*soat", s, re.IGNORECASE)
    mi = re.search(r"(\d+)\s*(?:daqiqa|min)", s, re.IGNORECASE)
    if h or mi:
        return (int(h[1]) * 3600 if h else 0) + (int(mi[1]) * 60 if mi else 0)
    return 0


def parse_page(url, html):
    match = DETAIL_RE.fullmatch(url)
    if not match or "/tarjima_seriallar/" in url or "/seriallar/" in url:
        return None
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.select_one("h1")
    raw_title = h1.get_text(" ", strip=True) if h1 else ""
    if re.search(r"\b\d+\s*-\s*\d+\s*qism|\bserial\b", raw_title, re.IGNORECASE):
        return None
    title = clean_title(raw_title)
    if not title or len(title) > 150:
        return None

    # Only accept single-movie HTTPS mp4 links for 480p and 720p.
    streams = {}
    for candidate in sorted(set(MP4_RE.findall(html))):
        lower = candidate.lower()
        if any(tag in lower for tag in ("_qism", "-qism", "seriya", "serial")):
            continue
        for q in QUALITIES:
            if re.search(rf"(?:_|[-/.]){q}p?\.mp4$", lower):
                streams.setdefault(str(q), candidate)
    if not streams:
        return None

    og = soup.select_one('meta[property="og:image"]')
    poster = (og.get("content") or "").strip() if og else ""
    if not poster.startswith("https://"):
        found = re.search(
            r"(?:https://kinolar\.tv)?(/_ld/\d+/\d+\.(?:jpg|jpeg|png|webp))", html
        )
        poster = SITE + found[1] if found else ""

    desc = soup.select_one('meta[name="description"]')
    about = (desc.get("content") or "").strip()[:800] if desc else ""

    lines = [ln.strip() for ln in soup.get_text("\n", strip=True).splitlines() if ln.strip()]
    facts = {}
    label_map = {
        "chiqqan yili:": "Yili",
        "yili:": "Yili",
        "davomiyligi:": "Davomiyligi",
        "davlat:": "Davlati",
        "davlati:": "Davlati",
        "tili:": "Tili",
    }
    for i, ln in enumerate(lines):
        low = ln.lower()
        if low in label_map and i + 1 < len(lines):
            val = lines[i + 1].strip()[:100]
            if val and not val.endswith(":"):
                facts[label_map[low]] = val
        elif low == "janr:" and i + 1 < len(lines):
            parts = []
            for nxt in lines[i + 1 : i + 8]:
                if nxt.endswith(":"):
                    break
                if nxt != ",":
                    parts.append(nxt.strip(" ,"))
            if parts:
                facts["Janr"] = " / ".join(parts)[:100]
    facts.setdefault("Tili", "O‘zbek tilida (Tarjima)")
    year_match = re.search(r"\b(19|20)\d{2}\b", facts.get("Yili", "") + " " + raw_title)
    year = year_match[0] if year_match else ""
    if year:
        facts["Yili"] = year
    duration = parse_duration(facts.get("Davomiyligi", ""))
    genres = [g.strip() for g in re.split(r"[,/]", facts.get("Janr", "")) if g.strip()]
    info = {}
    if about:
        info["about"] = about
    if facts:
        info["facts"] = facts
    if genres:
        info["genres"] = genres

    return {
        "source_url": url,
        "kinolar_id": int(match[1]),
        "title": title,
        "year": year,
        "poster": poster,
        "info": info,
        "duration": duration,
        "streams": streams,
    }


def _title_variants(text):
    variants = {normalize(text)}
    if "/" in text:
        variants.update(normalize(part) for part in text.split("/"))
    return {v for v in variants if len(v) >= 3}


def find_existing_video(db, source_url, title, year):
    """Return ('same_source'|'exists_video', code) if already present; else ('new', None)."""
    same = db.read("SELECT code FROM gm_films WHERE source=%s LIMIT 1", (source_url,))
    if same:
        return "same_source", same[0]["code"]
    wanted = _title_variants(title)
    if not wanted:
        return "new", None
    rows = db.read(
        """SELECT f.code, f.title, COALESCE(f.info->'facts'->>'Yili', '') AS year
        FROM gm_films f
        WHERE EXISTS (
            SELECT 1 FROM gm_videos v
            WHERE v.code=f.code AND v.kind='video' AND btrim(v.file_id)<>''
        )"""
    )
    for row in rows:
        existing_year = (row["year"] or "").strip()
        if year and existing_year and year != existing_year:
            continue
        if wanted & _title_variants(row["title"]):
            return "exists_video", row["code"]
    return "new", None


def verify_stream(http, url):
    r = http.get(url, headers={"Range": "bytes=0-0"}, timeout=15)
    if r.status_code != 206:
        return None
    cr = r.headers.get("Content-Range", "")
    if "/" not in cr:
        return None
    total_str = cr.rsplit("/", 1)[-1].strip()
    if not total_str.isdigit():
        return None
    size = int(total_str)
    if not (MIN_BYTES <= size <= MAX_BYTES):
        return None
    return size


def verify_poster(http, url):
    if not url or not url.startswith("https://"):
        return None
    r = http.get(url, timeout=15)
    if r.status_code != 200 or not r.headers.get("Content-Type", "").lower().startswith("image/"):
        return None
    if len(r.content) < 3000:
        return None
    return r.content


def allocate_film(db, item):
    """Create a non-colliding catalog entry (>= 50001) without touching uzmovi.net rows."""
    with db.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(20261223)")
        cur.execute("SELECT code FROM gm_films WHERE source=%s LIMIT 1", (item["source_url"],))
        existing = cur.fetchone()
        if existing:
            return existing["code"]
        cur.execute(
            """SELECT GREATEST(50000, COALESCE(MAX(code::bigint), 0)) + 1 AS next_code
            FROM gm_films WHERE code::bigint BETWEEN 50000 AND 999999"""
        )
        candidate = int(cur.fetchone()["next_code"])
        while True:
            cur.execute("SELECT 1 FROM gm_films WHERE code=%s", (str(candidate),))
            if not cur.fetchone():
                break
            candidate += 1
        code = str(candidate)
        info = item["info"] or {}
        search = normalize(item["title"])
        cur.execute(
            """INSERT INTO gm_films(code, title, search, poster, banner, source, holiday, info, episodes)
            VALUES (%s, %s, %s, %s, '', %s, false, %s, '{}')""",
            (code, item["title"], search, item["poster"], item["source_url"], Json(info)),
        )
        genres = {normalize(s) for s in info.get("genres", [])}
        facts = info.get("facts") or {}
        cats = {
            "horror": bool(genres & {"qorqinchli", "ujas", "horror", "qorqinchili"}),
            "comedy": bool(genres & {"komediya", "comedy"}),
            "india": "hindiston" in normalize(facts.get("Davlati", "")),
        }
        for genre, matched in cats.items():
            if matched:
                cur.execute(
                    "INSERT INTO gm_genres(genre, code) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (genre, code),
                )
    db.invalidate(code)
    return code


class DirectQueue:
    def __init__(self, db):
        self.db = db
        self.owner = uuid.uuid4().hex

    def reserve(self):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_direct_control SET lease=%s, expires=now()+interval '4 minutes'
                WHERE id=1 AND enabled AND (lease=%s OR expires<=now()) RETURNING id""",
                (self.owner, self.owner),
            )
            return bool(cur.fetchone())

    def heartbeat(self, reason=None):
        with self.db.cursor() as cur:
            if reason is None:
                cur.execute(
                    """UPDATE gm_direct_control SET expires=now()+interval '4 minutes'
                    WHERE id=1 AND enabled AND lease=%s RETURNING id""",
                    (self.owner,),
                )
            else:
                cur.execute(
                    """UPDATE gm_direct_control SET expires=now()+interval '4 minutes', reason=%s
                    WHERE id=1 AND enabled AND lease=%s RETURNING id""",
                    (reason, self.owner),
                )
            return bool(cur.fetchone())

    def release(self):
        with self.db.cursor() as cur:
            cur.execute(
                "UPDATE gm_direct_control SET expires=now(), lease='' WHERE id=1 AND lease=%s",
                (self.owner,),
            )

    def needs_scan(self):
        rows = self.db.read(
            """SELECT (last_scan IS NULL OR last_scan < now() - %s * interval '1 second') AS due
            FROM gm_direct_control WHERE id=1""",
            (SCAN_INTERVAL,),
        )
        return bool(rows and rows[0]["due"])

    def claim(self):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_direct_control SET expires=now()+interval '4 minutes'
                WHERE id=1 AND enabled AND lease=%s RETURNING id""",
                (self.owner,),
            )
            if not cur.fetchone():
                return None
            cur.execute(
                """SELECT * FROM gm_direct_queue
                WHERE state='pending' OR (state='running' AND updated < now() - interval '15 minutes')
                ORDER BY kinolar_id DESC NULLS LAST LIMIT 1 FOR UPDATE"""
            )
            row = cur.fetchone()
            if not row:
                return None
            cur.execute(
                """UPDATE gm_direct_queue SET state='running', attempts=attempts+1, updated=now()
                WHERE source_url=%s""",
                (row["source_url"],),
            )
            return dict(row)

    def finish(self, source_url, state, reason="", code=None):
        with self.db.cursor() as cur:
            cur.execute(
                """UPDATE gm_direct_queue SET state=%s, reason=%s,
                code=COALESCE(%s, code), updated=now() WHERE source_url=%s""",
                (state, reason[:200], code, source_url),
            )


def _record_queue(db, url, kinolar_id, state, reason="", item=None):
    with db.cursor() as cur:
        cur.execute(
            """INSERT INTO gm_direct_queue(source_url, kinolar_id, title, year, poster, info, duration, streams, state, reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (source_url) DO NOTHING""",
            (
                url,
                kinolar_id,
                (item or {}).get("title") or url.rsplit("/", 1)[-1],
                (item or {}).get("year") or "",
                (item or {}).get("poster") or "",
                Json((item or {}).get("info") or {}),
                (item or {}).get("duration") or 0,
                Json((item or {}).get("streams") or {}),
                state,
                reason[:200],
            ),
        )


def scan_once(db, queue, max_inspect=40):
    http = requests.Session()
    http.headers["User-Agent"] = UA
    added = 0
    try:
        sm = http.get(SITEMAP, timeout=20)
        if sm.status_code != 200:
            return 0
        matches = []
        for url in re.findall(r"<loc>(https://kinolar\.tv/load/[^<]+)</loc>", sm.text):
            m = DETAIL_RE.fullmatch(url)
            if m and "/tarjima_seriallar/" not in url and "/seriallar/" not in url:
                matches.append((int(m[1]), url))
        matches.sort(reverse=True)
        candidates = matches[:250]
        known = {
            r["source_url"]
            for r in db.read("SELECT source_url FROM gm_direct_queue")
        }
        inspected = 0
        for kid, url in candidates:
            if inspected >= max_inspect:
                break
            if url in known:
                continue
            if not queue.heartbeat(f"Tekshirilmoqda: #{kid}"):
                return added
            inspected += 1
            time.sleep(0.35)
            try:
                page = http.get(url, timeout=15)
                if page.status_code != 200:
                    continue
                item = parse_page(url, page.text)
                if not item:
                    _record_queue(db, url, kid, "skipped", "480/720 mp4 topilmadi")
                    continue
                dup_kind, dup_code = find_existing_video(
                    db, url, item["title"], item["year"]
                )
                if dup_kind == "exists_video":
                    _record_queue(
                        db, url, kid, "skipped", f"Bazada bor (#{dup_code})", item
                    )
                    continue
                if not verify_poster(http, item["poster"]):
                    _record_queue(db, url, kid, "skipped", "Poster ochilmadi", item)
                    continue
                valid_streams = {}
                for q_str, mp4_url in item["streams"].items():
                    size = verify_stream(http, mp4_url)
                    if size:
                        valid_streams[q_str] = {"url": mp4_url, "size": size}
                if not valid_streams:
                    _record_queue(
                        db, url, kid, "skipped", "Oqim yaroqsiz yoki >= 2 GB", item
                    )
                    continue
                item["streams"] = valid_streams
                _record_queue(db, url, kid, "pending", "", item)
                added += 1
            except Exception as exc:  # noqa: BLE001 - isolate bad pages
                _record_queue(db, url, kid, "skipped", type(exc).__name__)
        with db.cursor() as cur:
            cur.execute("UPDATE gm_direct_control SET last_scan=now() WHERE id=1")
    finally:
        http.close()
    return added


def upload_parallel(client, url, size, file_name, q, queue, workers=6, fetch=2 * 1024 * 1024):
    """Stream HTTP Range -> Telegram in parallel 512 KB parts (~11-14 MB RAM, 0 disk)."""
    part_size = 512 * 1024
    part_count = (size + part_size - 1) // part_size
    file_id = helpers.generate_random_long()
    parts_q = pyqueue.Queue(maxsize=12)
    stop = threading.Event()

    def reader():
        http = requests.Session()
        http.headers["User-Agent"] = UA
        pos = 0
        idx = 0
        buf = bytearray()
        try:
            while pos < size and not stop.is_set():
                end = min(size - 1, pos + fetch - 1)
                data = None
                for attempt in range(8):
                    if stop.is_set():
                        return
                    try:
                        r = http.get(
                            url,
                            headers={"Range": f"bytes={pos}-{end}"},
                            timeout=30,
                        )
                        r.raise_for_status()
                        if len(r.content) != (end - pos + 1):
                            raise OSError("Short range read")
                        data = r.content
                        break
                    except Exception:
                        if attempt == 7:
                            raise
                        time.sleep(min(15, 2**attempt))
                if data is None:
                    return
                pos += len(data)
                buf.extend(data)
                while len(buf) >= part_size or (pos >= size and buf):
                    take = min(part_size, len(buf))
                    chunk = bytes(buf[:take])
                    del buf[:take]
                    while not stop.is_set():
                        try:
                            parts_q.put((idx, chunk), timeout=1)
                            idx += 1
                            break
                        except pyqueue.Full:
                            continue
            if not stop.is_set() and idx != part_count:
                raise OSError(f"Part count mismatch: {idx} != {part_count}")
        except Exception as exc:  # noqa: BLE001 - forwarded to upload loop
            if not stop.is_set():
                try:
                    parts_q.put(exc, timeout=2)
                except pyqueue.Full:
                    pass
        finally:
            http.close()
            while True:
                try:
                    parts_q.put(None, timeout=1)
                    break
                except pyqueue.Full:
                    if stop.is_set():
                        break

    async def run_upload():
        ev_loop = client.loop
        sem = asyncio.Semaphore(workers)
        sent_bytes = 0
        last_pct = -10
        last_beat = time.monotonic()
        errors_seen = []
        tasks = set()

        async def send_part(idx, part):
            nonlocal sent_bytes, last_pct, last_beat
            try:
                req = functions.upload.SaveBigFilePartRequest(
                    file_id, idx, part_count, part
                )
                for attempt in range(5):
                    if stop.is_set():
                        return
                    try:
                        ok = await client(req)
                        if not ok:
                            raise RuntimeError(f"Part {idx} rejected")
                        break
                    except errors.FloodWaitError as exc:
                        await asyncio.sleep(exc.seconds + 1)
                    except (OSError, errors.RPCError):
                        if attempt == 4:
                            raise
                        await asyncio.sleep(min(15, 2**attempt))
                sent_bytes += len(part)
                now = time.monotonic()
                if now - last_beat >= 30:
                    last_beat = now
                    if not queue.heartbeat():
                        errors_seen.append(RuntimeError("To‘xtatildi"))
                        stop.set()
                        return
                pct = int(sent_bytes * 100 / size) if size else 100
                if pct >= last_pct + 20 or sent_bytes == size:
                    last_pct = pct
                    print(f"DIRECT {file_name} {q}p: {pct}%", flush=True)
            except Exception as exc:  # noqa: BLE001
                errors_seen.append(exc)
                stop.set()
            finally:
                sem.release()

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        try:
            while not errors_seen:
                item = await ev_loop.run_in_executor(None, parts_q.get)
                if item is None:
                    break
                if isinstance(item, Exception):
                    errors_seen.append(item)
                    stop.set()
                    break
                idx, part = item
                await sem.acquire()
                if errors_seen:
                    sem.release()
                    break
                task = ev_loop.create_task(send_part(idx, part))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            if tasks:
                await asyncio.gather(*tasks)
            if errors_seen:
                raise errors_seen[0]
        finally:
            stop.set()
            while not parts_q.empty():
                try:
                    parts_q.get_nowait()
                except pyqueue.Empty:
                    break
            t.join(timeout=5)
        return types.InputFileBig(file_id, part_count, file_name)

    return client.loop.run_until_complete(run_upload())


def process_job(client, target, db, queue, job):
    code = job["code"] or allocate_film(db, job)
    queue.finish(job["source_url"], "running", "", code=code)
    streams = job["streams"] or {}
    http = requests.Session()
    http.headers["User-Agent"] = UA
    try:
        poster_bytes = verify_poster(http, job["poster"])
        for q in QUALITIES:
            meta = streams.get(str(q))
            if not meta:
                continue
            db.invalidate(code)
            if db.media(code, 1, q):
                continue
            if not queue.heartbeat(f"#{code} {job['title']} · {q}p"):
                queue.finish(job["source_url"], "pending", "", code=code)
                return
            uploaded = upload_parallel(
                client,
                meta["url"],
                int(meta["size"]),
                f"{code}_{q}.mp4",
                q,
                queue,
            )
            db.invalidate(code)
            if db.media(code, 1, q):
                continue
            thumb = None
            if poster_bytes:
                thumb = io.BytesIO(poster_bytes)
                thumb.name = "poster.jpg"
            w, h = (854, 480) if q == 480 else (1280, 720)
            attrs = [
                DocumentAttributeVideo(
                    duration=int(job.get("duration") or 0),
                    w=w,
                    h=h,
                    supports_streaming=True,
                )
            ]
            # Use "-" so bot.py skips title-vs-search mismatch and preserves full
            # catalog metadata (and avoids the 150-char caption title limit).
            client.send_file(
                target,
                uploaded,
                caption=f"{code} - | {q}p | 1",
                thumb=thumb,
                mime_type="video/mp4",
                supports_streaming=True,
                attributes=attrs,
            )
            saved = False
            for _ in range(30):
                db.invalidate(code)
                if db.media(code, 1, q):
                    saved = True
                    break
                time.sleep(1.5)
            if not saved:
                raise RuntimeError(f"Bot {code} {q}p ni saqlamadi")
        queue.finish(job["source_url"], "done", "", code=code)
    finally:
        http.close()


def main():
    db = Store()
    api = Telegram(os.environ["BOT_TOKEN"])
    third = tertiary(db, db.staff)
    if not third:
        return
    queue = DirectQueue(db)
    if not queue.reserve():
        return
    event_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(event_loop)
    client = None
    try:
        api_id, api_hash, session = credentials(db, third, third=True)
        me = api("getMe")
        client = TelegramClient(
            StringSession(session),
            api_id,
            api_hash,
            receive_updates=False,
            flood_sleep_threshold=0,
        )
        client.connect()
        if not client.is_user_authorized() or client.get_me().id != third.admin:
            raise RuntimeError("3-hisob sessiyasini tekshiring.")
        target = client.get_entity("@" + me["username"])
        while queue.heartbeat():
            if queue.needs_scan():
                added = scan_once(db, queue)
                print("DIRECT scan qo‘shildi:", added, flush=True)
            job = queue.claim()
            if not job:
                if not queue.heartbeat("Navbat bo‘sh · kutilmoqda"):
                    return
                return
            try:
                process_job(client, target, db, queue, job)
            except Exception as exc:  # noqa: BLE001 - isolate bad item
                print("DIRECT ERR:", job["source_url"], type(exc).__name__, exc, flush=True)
                queue.finish(job["source_url"], "error", f"{type(exc).__name__}: {exc}")
    finally:
        queue.release()
        try:
            if client and client.is_connected():
                client.disconnect()
        finally:
            event_loop.close()
            asyncio.set_event_loop(None)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - avoid logging session data
        raise SystemExit("Kinolar.tv yuklash to‘xtadi · " + type(exc).__name__) from None

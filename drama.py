"""Telegram-only drama delivery. No media bytes are downloaded by the worker."""

import re
import time

from psycopg2.extras import Json

from catalog import normalize
from idub import EP, clean
from media_import import video_quality
from telegram_api import button

SOURCE = "@Drama_tv_robot"


def local(remote):
    return str(8000000 + remote)


def panel(db, op, say):
    with db.cursor() as cur:
        if op == "start":
            cur.execute("""UPDATE gm_import_control SET resume_movies=CASE WHEN drama_mode THEN resume_movies ELSE enabled END,
                drama_mode=true,enabled=true WHERE id=1""")
        elif op == "stop":
            cur.execute("""UPDATE gm_import_control SET enabled=resume_movies,drama_mode=false,resume_movies=false
                WHERE id=1 AND drama_mode""")
        elif op == "retry":
            cur.execute(
                "UPDATE gm_dramas SET state='pending',retry_at=now() WHERE state='review'"
            )
        cur.execute("""SELECT enabled AND drama_mode AS active,wait_until>now() AS waiting,
            (SELECT count(*) FROM gm_dramas) AS total,
            (SELECT count(*) FROM gm_dramas WHERE state='done') AS done,
            (SELECT count(*) FROM gm_dramas WHERE state='review') AS review,
            (SELECT title FROM gm_dramas WHERE state='running' LIMIT 1) AS title
            FROM gm_import_control WHERE id=1""")
        r = cur.fetchone()
    if op in ("start", "stop", "retry") and callable(db.wake_import):
        db.wake_import()
    status = (
        ("Cheklov tugashi kutilmoqda" if r["waiting"] else "Faol")
        if r["active"]
        else "To‘xtagan"
    )
    return say(
        f"🎭 Dramalar · {status}\n{SOURCE}\n\nKatalog · {r['total']}\nYig‘ilgan · {r['done']}\nTekshiruvda · {r['review']}\nHozir · {r['title'] or '—'}\n\nDrama importi birinchi hisobda ishlaydi. Kino navbati vaqtincha kutadi va keyin davom etadi.",
        [
            [
                button("✅", "Boshlash", "drama:start", "success"),
                button("❗️", "To‘xtatish", "drama:stop"),
            ],
            [
                button("🔎", "Holat", "drama:status"),
                button("📝", "Qayta urinish", "drama:retry"),
            ],
            [button("👑", "Owner menyusi", "admin")],
        ],
    )


def parse_episode(msg, search):
    if msg.out or msg.noforwards or not msg.video:
        return None
    text = msg.raw_text or ""
    matches = list(EP.finditer(text))
    if len(matches) != 1:
        return None
    match = matches[0]
    if normalize(clean(text[: match.start()])) != search:
        return None
    n = int(match[1])
    if not 1 <= n <= 9999:
        return None
    try:
        quality = video_quality(
            text, msg.file.height, getattr(msg.file, "width", None), allow_original=True
        )
    except ValueError:
        quality = 0
    return (
        n,
        quality,
        bool(re.search(r"\b(?:final|tugallandi|yakunlandi)\b", text, re.IGNORECASE)),
    )


def prepare(db, row, end):
    code = local(row["remote"])
    url = f"https://t.me/Drama_tv_robot?start={row['remote']}"
    with db.cursor() as cur:
        cur.execute(
            """INSERT INTO gm_films AS f(code,title,search,source,poster,info,episodes)
            VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(code) DO UPDATE SET
            poster=coalesce(nullif(excluded.poster,''),f.poster), episodes=excluded.episodes
            WHERE f.source=excluded.source AND f.search=excluded.search RETURNING code""",
            (
                code,
                row["title"],
                row["search"],
                url,
                row["poster"],
                Json({"genres": row["genres"], "facts": {"Tili": "O‘zbekcha"}}),
                Json({str(i): "" for i in range(1, end + 1)}),
            ),
        )
        if not cur.fetchone():
            raise ValueError("Kod band")
        cur.execute(
            "UPDATE gm_dramas SET expected=greatest(expected,%s) WHERE remote=%s",
            (end, row["remote"]),
        )
    db.invalidate(code)


def present(db, code):
    return {
        r["episode"]
        for r in db.read(
            "SELECT episode FROM gm_videos WHERE code=%s AND kind='video' AND btrim(file_id)<>''",
            (code,),
        )
    }


def collect(client, source, target, queue, row):
    from source_limits import check_replies

    db = queue.db
    code = local(row["remote"])
    end = row["expected"]
    queue.check()
    prepare(db, row, end)
    have = present(db, code)
    if set(range(1, end + 1)) <= have:
        return ""
    queue.pace()
    queue.check()
    sent = client.send_message(source, f"/start {row['remote']}")
    cursor = sent.id
    quiet = 0
    received = False
    prompted = False
    final_seen = False
    for _ in range(180):
        time.sleep(1.5)
        queue.check()
        messages = list(
            client.iter_messages(source, min_id=cursor, limit=100, reverse=True)
        )
        check_replies(messages)
        if (
            not received
            and not prompted
            and any(
                "drama kodini kiriting" in (m.raw_text or "").casefold()
                for m in messages
            )
            and not any(m.video for m in messages)
        ):
            queue.pace()
            queue.check()
            sent = client.send_message(source, str(row["remote"]))
            cursor = sent.id
            prompted = True
            continue
        quiet = 0 if messages else quiet + 1
        for msg in messages:
            cursor = max(cursor, msg.id)
            item = parse_episode(msg, row["search"])
            if not item:
                continue
            n, q, final = item
            received = True
            final_seen = final_seen or final
            if n > end:
                end = n
                prepare(db, row, end)
            if n in have:
                continue
            queue.check()
            client.send_file(
                target,
                msg.media,
                caption=f"{code} - | {q}p | {n}",
                parse_mode=None,
                silent=True,
            )
            for pause in (0.6, 1, 2, 4, 8):
                time.sleep(pause)
                if db.media(code, n, q):
                    have.add(n)
                    break
            else:
                raise RuntimeError("Video tasdiqlanmadi")
        if final_seen and len(have) >= end and set(range(1, end + 1)) <= have:
            break
        if quiet >= (4 if received else 10):
            break
    if not received:
        return "Video topilmadi yoki nom mos kelmadi"
    missing = set(range(1, end + 1)) - present(db, code)
    if missing:
        return f"{len(missing)} qism yetishmaydi · {min(missing)}-qismdan"
    return ""


def probe_once(db):
    import asyncio

    from telethon.sessions import StringSession
    from telethon.sync import TelegramClient

    from access import credentials, secondary

    with db.cursor() as cur:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS gm_anime_probe5(bot text PRIMARY KEY, data jsonb NOT NULL, created timestamptz NOT NULL DEFAULT now())"
        )
    if db.read("SELECT 1 FROM gm_anime_probe5 LIMIT 1"):
        return

    def dump(msg):
        btns = []
        for row in msg.buttons or []:
            btns.append(
                [
                    {
                        "text": b.text,
                        "data": bool(b.data),
                        "url": getattr(b, "url", None)
                        or getattr(b.button, "url", None),
                    }
                    for b in row
                ]
            )
        f = getattr(msg, "file", None)
        return {
            "id": msg.id,
            "photo": bool(msg.photo),
            "video": bool(msg.video),
            "doc": bool(msg.document),
            "noforwards": bool(msg.noforwards),
            "text": (msg.raw_text or "")[:600],
            "buttons": btns[:10],
            "file_name": getattr(f, "name", None) if f else None,
            "height": getattr(f, "height", None) if f else None,
            "width": getattr(f, "width", None) if f else None,
        }

    sec = secondary(db, db.staff)
    account = sec or db.staff
    login = credentials(db, account, second=bool(sec))
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    client = None
    try:
        api_id, api_hash, session = login
        client = TelegramClient(
            StringSession(session),
            api_id,
            api_hash,
            receive_updates=False,
            flood_sleep_threshold=0,
        )
        client.connect()
        src = client.get_entity("@topanimeuz_bot")
        e = {"account": account.admin, "steps": []}
        try:
            for q in ("153", "1", "999999"):
                s = client.send_message(src, q)
                time.sleep(2.5)
                msgs = list(
                    client.iter_messages(src, min_id=s.id, limit=8, reverse=True)
                )
                e["steps"].append({"q": q, "msgs": [dump(m) for m in msgs]})
                if q == "153":
                    cur_msgs = msgs
                    last_id = s.id
                    for _step in range(5):
                        pick = None
                        for m in cur_msgs:
                            for row in m.buttons or []:
                                for b in row:
                                    if not b.data:
                                        continue
                                    txt = (b.text or "").casefold()
                                    if any(
                                        k in txt
                                        for k in (
                                            "tomosha",
                                            "o'zbek",
                                            "oʻzbek",
                                            "anibro",
                                            "fasl",
                                            "1-qism",
                                        )
                                    ) or txt.strip() in ("1", "1-12", "1-13"):
                                        pick = b
                                        break
                                if pick:
                                    break
                            if pick:
                                break
                        if not pick:
                            for m in cur_msgs:
                                for row in m.buttons or []:
                                    for b in row:
                                        txt = (b.text or "").casefold()
                                        if b.data and not any(
                                            x in txt
                                            for x in (
                                                "sevimli",
                                                "baholash",
                                                "izoh",
                                                "menyu",
                                                "orqaga",
                                            )
                                        ):
                                            pick = b
                                            break
                                    if pick:
                                        break
                                if pick:
                                    break
                        if not pick:
                            break
                        res = pick.click()
                        time.sleep(3.0)
                        cur_msgs = list(
                            client.iter_messages(
                                src, min_id=last_id, limit=12, reverse=True
                            )
                        )
                        e["steps"].append(
                            {
                                "click": pick.text,
                                "cb": getattr(res, "message", None),
                                "msgs": [dump(x) for x in cur_msgs],
                            }
                        )
                        if any(x.video for x in cur_msgs):
                            break
                        if cur_msgs:
                            last_id = cur_msgs[-1].id - 1
        except Exception as exc:  # noqa: BLE001 - diagnostic probe
            e["error"] = f"{type(exc).__name__}: {exc}"
        with db.cursor() as cur:
            cur.execute(
                "INSERT INTO gm_anime_probe5(bot, data) VALUES (%s, %s) ON CONFLICT (bot) DO NOTHING",
                ("@topanimeuz_bot", Json(e)),
            )
    finally:
        if client and client.is_connected():
            client.disconnect()
        loop.close()
        asyncio.set_event_loop(None)


def run(client, source, target, queue):
    from telethon import errors

    from import_queue import Paused
    from source_limits import SourceCooldown

    db = queue.db
    failures = 0
    while True:
        try:
            queue.check()
            with db.cursor() as cur:
                cur.execute("""UPDATE gm_dramas SET state='running' WHERE remote=(
                    SELECT remote FROM gm_dramas WHERE state='running' OR (state IN ('pending','review') AND retry_at<=now())
                    ORDER BY (state='running') DESC,(remote=234) DESC,(poster<>'') DESC,remote LIMIT 1 FOR UPDATE)
                    RETURNING *""")
                row = cur.fetchone()
                if not row:
                    cur.execute(
                        """UPDATE gm_import_control SET enabled=resume_movies,drama_mode=false,resume_movies=false
                        WHERE id=1 AND lease=%s AND drama_mode""",
                        (queue.owner,),
                    )
                    return
            try:
                reason = collect(client, source, target, queue, row)
            except SourceCooldown as exc:
                queue.cooldown(exc.seconds, estimated=exc.estimated)
                return
            except errors.FloodWaitError as exc:
                queue.cooldown(exc.seconds + 3, telegram=True)
                return
            except (ValueError, RuntimeError) as exc:
                reason = type(exc).__name__
            failures = failures + 1 if reason else 0
            with db.cursor() as cur:
                cur.execute(
                    """UPDATE gm_dramas SET state=%s,reason=%s,retry_at=now()+interval '6 hours' WHERE remote=%s""",
                    ("review" if reason else "done", reason, row["remote"]),
                )
            if failures >= 3:
                queue.cooldown(15 * 60, silent=True)
                return
        except Paused:
            return

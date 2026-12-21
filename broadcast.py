"""Owner-approved text announcements. A claimed delivery is never blindly replayed."""

import json
import urllib.error
import uuid

from telegram_api import button

SCHEMA = """
CREATE TABLE IF NOT EXISTS gm_subscribers (
  chat_id bigint PRIMARY KEY CHECK (chat_id>0),
  active boolean NOT NULL DEFAULT true
);
CREATE TABLE IF NOT EXISTS gm_cast (
  owner_id bigint PRIMARY KEY,
  token text NOT NULL UNIQUE,
  state text NOT NULL,
  body text NOT NULL DEFAULT '',
  resume_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS gm_outbox (
  token text REFERENCES gm_cast(token) ON DELETE CASCADE,
  chat_id bigint REFERENCES gm_subscribers(chat_id),
  state text NOT NULL DEFAULT 'pending',
  PRIMARY KEY (token,chat_id)
);
CREATE INDEX IF NOT EXISTS gm_pending_delivery ON gm_outbox(token,chat_id) WHERE state='pending';
"""


def subscribe(db, chat, active):
    with db.cursor() as cur:
        cur.execute(
            """INSERT INTO gm_subscribers(chat_id,active) VALUES(%s,%s)
        ON CONFLICT(chat_id) DO UPDATE SET active=excluded.active
        WHERE gm_subscribers.active<>excluded.active""",
            (chat, active),
        )


def audience(db):
    return db.read("SELECT count(*) AS total FROM gm_subscribers WHERE active")[0][
        "total"
    ]


def current(db, owner):
    rows = db.read(
        """SELECT c.token,c.state,c.body,count(o.chat_id) AS total,
        count(*) FILTER (WHERE o.state='sent') AS sent,
        count(*) FILTER (WHERE o.state='failed') AS failed,
        count(*) FILTER (WHERE o.state='claimed') AS unknown
        FROM gm_cast c LEFT JOIN gm_outbox o ON c.token=o.token
        WHERE c.owner_id=%s GROUP BY c.owner_id""",
        (owner,),
    )
    return rows[0] if rows else None


def announcement(db, owner, cmd, text, action, say):
    """Called only after verifying the private sender is the configured owner."""
    back = [button("👑", "Owner menyusi", "admin")]
    explicit = cmd in ("/broadcast", "/cancel") or action.startswith("cast:")
    if not explicit and (not text or cmd.startswith("/") or action):
        return False
    if not explicit and not db.read(
        "SELECT 1 FROM gm_cast WHERE owner_id=%s AND state='writing'", (owner,)
    ):
        return False
    state = current(db, owner)
    op = action.split(":")[1] if action.startswith("cast:") else "write"
    token = action.split(":")[-1] if action.count(":") == 2 else ""
    if cmd == "/cancel":
        op = "cancel"
        token = state["token"] if state else ""
    if op == "send":
        with db.cursor() as cur:
            cur.execute(
                """UPDATE gm_cast SET state='sending' WHERE token=%s AND owner_id=%s
            AND state='draft' AND body<>'' RETURNING token""",
                (token, owner),
            )
            if cur.fetchone():
                cur.execute(
                    """INSERT INTO gm_outbox(token,chat_id)
                SELECT %s,chat_id FROM gm_subscribers WHERE active""",
                    (token,),
                )
        if callable(db.wake_broadcast):
            db.wake_broadcast()
        state = current(db, owner)
        op = "status"
    if op == "cancel":
        with db.cursor() as cur:
            cur.execute(
                """UPDATE gm_cast SET state='stopped' WHERE token=%s AND owner_id=%s
            AND state IN ('writing','draft','sending')""",
                (token, owner),
            )
        state = current(db, owner)
        op = "status"
    if op == "status" or (state and state["state"] == "sending"):
        if not state:
            say("Hozircha xabar tarqatilmagan.", [back])
            return True
        labels = {
            "sending": "Yuborilmoqda",
            "stopped": "To‘xtagan",
            "done": "Yakunlandi",
            "draft": "Tasdiq kutilmoqda",
            "writing": "Matn kutilmoqda",
        }
        rows = [[button("🔎", "Holatni yangilash", "cast:status")]]
        if state["state"] in ("sending", "draft", "writing"):
            rows.append(
                [button("❗️", "To‘xtatish", "cast:cancel:" + state["token"], "danger")]
            )
        say(
            f"📣 {labels[state['state']]}\nJami {state['total']} · Yuborildi {state['sent']}\nXatolar {state['failed']} · Tasdiqlanmagan {state['unknown']}",
            rows + [back],
        )
        return True
    body = (
        text.partition(" ")[2].strip()
        if cmd == "/broadcast"
        else ("" if action else text)
    )
    if len(body.encode("utf-16-le")) // 2 > 3500:
        say("Matnni 3500 belgigacha qisqartiring.", [back])
        return True
    token = uuid.uuid4().hex
    with db.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (owner,))
        cur.execute(
            "DELETE FROM gm_cast WHERE owner_id=%s AND state<>'sending'", (owner,)
        )
        cur.execute(
            """INSERT INTO gm_cast(owner_id,token,state,body)
          VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING token""",
            (owner, token, "draft" if body else "writing", body),
        )
        created = cur.fetchone()
    if not created:
        say("Oldingi tarqatish yakunlanishini kuting.", [back])
        return True
    cancel = [button("❗️", "Bekor qilish", "cast:cancel:" + token, "danger")]
    if body:
        say(
            f"📣 Xabar namunasi · {audience(db)} obunachi\n\n{body}\n\n/stop — xabarlardan chiqish",
            [
                [button("✅", "Hammaga yuborish", "cast:send:" + token, "success")],
                cancel,
            ],
        )
    else:
        say(
            "📣 Xabar matnini yuboring. Avval namunasini ko‘rasiz. Bekor qilish uchun /cancel yozing.",
            [cancel],
        )
    return True


def deliver_one(db, api, owner):
    with db.cursor() as cur:
        cur.execute(
            """SELECT token,body,greatest(0,extract(epoch from resume_at-now())) AS delay
            FROM gm_cast WHERE owner_id=%s AND state='sending' FOR UPDATE SKIP LOCKED""",
            (owner,),
        )
        job = cur.fetchone()
        if not job:
            return None
        if job["delay"]:
            return min(30, float(job["delay"]))
        cur.execute(
            """UPDATE gm_outbox SET state='claimed' WHERE token=%s AND chat_id=(
             SELECT o.chat_id FROM gm_outbox o JOIN gm_subscribers s USING(chat_id)
             WHERE o.token=%s AND o.state='pending' AND s.active ORDER BY o.chat_id LIMIT 1)
             RETURNING chat_id""",
            (job["token"], job["token"]),
        )
        row = cur.fetchone()
        if not row:
            cur.execute(
                "UPDATE gm_cast SET state='done' WHERE token=%s", (job["token"],)
            )
            return None
    chat = row["chat_id"]
    result, blocked, wait = "sent", False, 0
    try:
        api(
            "sendMessage",
            chat_id=chat,
            text=job["body"] + "\n\n/stop — xabarlardan chiqish",
        )
    except urllib.error.HTTPError as error:
        result, blocked = "failed", error.code == 403
        if error.code == 429:
            try:
                wait = max(
                    1, int(json.load(error).get("parameters", {}).get("retry_after", 5))
                )
            except (ValueError, AttributeError, TypeError):
                wait = 5
            result = "pending"
    except Exception:  # noqa: BLE001 - timed-out requests may have reached the chat
        result = "claimed"
    with db.cursor() as cur:
        cur.execute(
            "UPDATE gm_outbox SET state=%s WHERE token=%s AND chat_id=%s",
            (result, job["token"], chat),
        )
        if blocked:
            cur.execute(
                "UPDATE gm_subscribers SET active=false WHERE chat_id=%s", (chat,)
            )
        if wait:
            cur.execute(
                "UPDATE gm_cast SET resume_at=now()+%s*interval '1 second' WHERE token=%s",
                (wait, job["token"]),
            )
    return max(0.09, wait)

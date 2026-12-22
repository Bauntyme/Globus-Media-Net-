"""One private countdown per import restriction, persisted across deployments."""

import json
from datetime import timedelta, timezone
from urllib.error import HTTPError

from telegram_api import button

TASHKENT = timezone(timedelta(hours=5))


def notice_text(row):
    if row["notice_kind"] == "blocked":
        return (
            "⛔ Avto yuklash cheklovda\n\nTelegram cheklov muddatini ko‘rsatmadi. "
            "Import to‘xtatildi. Qayta boshlashdan oldin cheklovni tekshiring."
        )
    remaining = row["delay"]
    if not remaining:
        if row["notice_kind"] in ("silent", "estimate") and row["enabled"]:
            return "🔎 Kutish tugadi. Manba holati navbatdagi video javobi orqali tekshiriladi."
        return "✅ Avto yuklash uchun kutish muddati tugadi.\n" + (
            "Navbat avtomatik davom etadi." if row["enabled"] else "Import o‘chirilgan."
        )
    source = "Telegram" if row["notice_kind"] == "telegram" else "@Zakirovs_ai"
    heading = "Avto yuklash cheklovda"
    hours, tail = divmod(remaining, 3600)
    minutes, seconds = divmod(tail, 60)
    duration = (
        f"{hours} soat " if hours else ""
    ) + f"{minutes} daqiqa {seconds} soniya"
    end = row["wait_until"].astimezone(TASHKENT)
    if row["notice_kind"] in ("estimate", "silent"):
        reason = (
            "Manba limit muddatini ko‘rsatmadi."
            if row["notice_kind"] == "estimate"
            else "Javob kelmadi. Limit tasdiqlanmadi."
        )
        return (
            f"🔎 {source} · {reason}\nQayta tekshiruvgacha {duration}\n"
            f"Tekshiruv · {end:%H:%M:%S} (Toshkent)"
        )
    state = (
        "Vaqt tugagach avtomatik davom etadi."
        if row["enabled"]
        else "Import o‘chirilgan."
    )
    return (
        f"⏳ {heading}\n\nManba · {source}\n"
        f"Qoldi · {duration}\nKutish tugaydi · {end:%d.%m %H:%M:%S} (Toshkent)\n\n{state}"
    )


def import_state(db, api, slot=None):
    """Check the DB clock only. Reserve delivery before doing network I/O."""
    owner = db.staff.owner
    if slot not in (None, 1, 2):
        raise ValueError("Hisob raqami")
    table = "gm_import_timing" if slot else "gm_import_control"
    enabled = (
        "(SELECT enabled FROM gm_import_control WHERE id=1) AS enabled"
        if slot
        else "enabled"
    )
    key = int(slot or 1)
    with db.cursor() as cur:
        cur.execute(f"""SELECT {enabled}, notice_kind, notice_owner, notice_message, wait_until,
            greatest(0,ceil(extract(epoch FROM wait_until-now())))::bigint AS delay,
            greatest(0,ceil(extract(epoch FROM notice_due-now())))::bigint AS due
            FROM {table} WHERE id={key}""")
        row = cur.fetchone()
        if not row["notice_kind"]:
            return row
        if row["due"]:
            # A delayed notification must not extend the actual restriction.
            row["tick"] = (
                min(row["due"], row["delay"]) if row["enabled"] else row["due"]
            )
            return row
        cur.execute(
            f"""UPDATE {table} SET notice_due=now()+interval '60 seconds'
            WHERE id={key} AND notice_due<=now() AND notice_kind=%s AND wait_until=%s
            RETURNING notice_due""",
            (row["notice_kind"], row["wait_until"]),
        )
        reservation = cur.fetchone()
        if not reservation:
            row["tick"] = 5
            return row

    message = row["notice_message"] if row["notice_owner"] == owner else None
    delay = row["delay"]
    done = not delay or row["notice_kind"] == "blocked"
    tick = delay if not done else 0
    if message and not done:
        # Already notified once for this restriction; stay silent until it expires.
        with db.cursor() as cur:
            cur.execute(
                f"""UPDATE {table} SET notice_due=least(wait_until,now()+%s*interval '1 second')
                WHERE id={key} AND notice_due=%s AND wait_until=%s""",
                (tick, reservation["notice_due"], row["wait_until"]),
            )
        row["tick"] = tick
        return row
    payload = {
        "chat_id": owner,
        "text": (f"{slot}-hisob · " if slot else "") + notice_text(row),
        "reply_markup": {
            "inline_keyboard": [[button("🔎", "Import holati", "import:status")]]
        },
    }
    try:
        if message:
            api("editMessageText", message_id=message, **payload)
        elif message is None and (not done or row["notice_kind"] == "blocked"):
            message = api("sendMessage", **payload)["message_id"]
    except HTTPError as error:
        if error.code == 429:
            try:
                tick = max(1, int(json.load(error)["parameters"]["retry_after"]))
            except (ValueError, KeyError, TypeError):
                tick = 60
        elif error.code == 403:
            message = 0
        elif error.code == 400:
            # Never send duplicate messages on 400; keep existing id if uneditable.
            pass
        else:
            tick = 30
    except Exception as exc:  # noqa: BLE001 - an alert must never stop the importer
        print("Import xabari yuborilmadi", type(exc).__name__, flush=True)
        tick = 30

    with db.cursor() as cur:
        cur.execute(
            f"""UPDATE {table} SET
            reason=CASE WHEN wait_until<=now() AND notice_kind IN ('source','telegram','silent','estimate') THEN '' ELSE reason END,
            notice_kind=%s,notice_owner=%s,
            notice_message=%s,notice_due=least(wait_until,now()+%s*interval '1 second')
            WHERE id={key} AND notice_due=%s AND wait_until=%s""",
            (
                "" if done else row["notice_kind"],
                None if done else owner,
                None if done else message,
                tick,
                reservation["notice_due"],
                row["wait_until"],
            ),
        )
    if not done:
        row["tick"] = min(tick, delay)
    return row

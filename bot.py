import os
import re
import urllib.error

from access import Staff, owner_id, ready, secondary, tertiary
from broadcast import announcement, audience, subscribe
from catalog import resolve_code, valid_code
from direct_state import direct_control
from import_queue import BUTTON_GAP, ImportQueue, embedded
from media_import import QUALITY, SOURCE, parse_video, video_quality
from telegram_api import button, poll
from video_intake import (
    PROMPTS,
    QUESTION,
    duplicate_text,
    finish,
    inspect_video,
    intake,
    quality_name,
)

PAGE = 50
HOME = [button("🏠", "Bosh menyu", "home")]
HELP_UPLOAD = """📥 Videoni shu chatga yuboring yoki izohi bilan forward qiling.

Bot izoh va fayl nomidan kod, sifat hamda qismni qidiradi. Izohdagi tavsifni ham saqlaydi. Kod bo‘lmasa, videoga bog‘langan savolga raqam bilan javob bering.

🎬 Toshqin dengiz
🔢 Kod: 9247
📺 12-qism · 720p
📝 Tavsif: ...

Yangi kino uchun kod bilan birga nomini ham yozishingiz mumkin. Masalan, 10001 Qish ertagi.

Qo‘lda qo‘shish uchun izohga 10001 Qish ertagi | 720p | 1 yozing. Mavjud videoga javob qilib /bind 9247 12 720p yozish ham mumkin."""


def app_button(code=""):
    link = os.environ.get("WEBAPP_URL", "").rstrip("/")
    if not link.startswith("https://"):
        return []
    if code:
        link += "/?film=" + code
    return [
        [
            {
                "text": "🎬 " + ("Filmni ochish" if code else "Mini App’ni ochish"),
                "style": "success",
                "web_app": {"url": link},
            }
        ]
    ]


def panel_button(owner):
    return [
        button(
            "👑" if owner else "📝",
            "Owner menyusi" if owner else "Admin menyusi",
            "admin",
        )
    ]


def panel(owner):
    rows = [
        [
            button("🎬", "Kino qo‘shish", "add", "success"),
            button("📝", "Biriktirish", "bindhelp"),
        ],
        [
            button("📺", "Videolar", "ready:0"),
            button("❗️", "Kino o‘chirish", "delete", "danger"),
        ],
    ]
    if owner:
        rows.extend(
            [
                [
                    button("🔥", "Avto yuklash", "import:status", "success"),
                    button("🏆", "Statistika", "stats"),
                ],
                [
                    button("🎬", "Kinolar.tv (3-hisob)", "direct:status", "success"),
                ],
                [
                    button("📝", "Xabar tarqatish", "cast:write"),
                    button("🔎", "Xabar holati", "cast:status"),
                ],
                [button("🪪", "Admin va ulanish", "accounts")],
            ]
        )
    return rows + [HOME]


def menu(owner, editor=False):
    rows = app_button() + [
        [button("🔎", "Qidirish", "search"), button("🔥", "Katalog", "page:0")],
        [button("🏆", "Eng ko‘p ko‘rilganlar", "popular:0")],
        [
            button("📺", "Botdagi videolar", "ready:0", "success"),
            button("🔮", "Tasodifiy", "random"),
        ],
        [button("❓", "Yordam", "help"), button("🪪", "Mening ID", "id")],
    ]
    if owner or editor:
        rows.append(panel_button(owner))
    return rows


def parts(film):
    return sorted(
        set(map(int, film["episodes"])) | {ep for ep, _ in film["versions"]} or {1}
    )


def choose_quality(film, part, preferred=None):
    choices = [q for ep, q in film["versions"] if ep == part]
    return preferred if preferred in choices else max(choices, default=None)


def available_parts(film):
    return sorted({ep for ep, _ in film["versions"]})


def user_watched(db, chat, code, *, mark=None):
    fn = getattr(db, "mark_watched" if mark is not None else "watched", None)
    res = (
        fn(chat, code, mark)
        if mark is not None and callable(fn)
        else (fn(chat, code) if callable(fn) else None)
    )
    return set(res) if isinstance(res, (set, list, tuple, frozenset)) else set()


def _episode_button(label, action, *, active=False, seen=False):
    if active:
        return button("✅", label, action, "success")
    if seen:
        return {"text": f"🔴 {label}", "callback_data": action, "style": "danger"}
    if "-" not in label:
        return {"text": label, "callback_data": action, "style": "primary"}
    return button("📺", label, action, "primary")


def _range_tabs(numbers, page_idx, make_callback):
    if len(numbers) <= PAGE:
        return []
    tabs = []
    total_pages = (len(numbers) + PAGE - 1) // PAGE
    for p in range(total_pages):
        chunk = numbers[p * PAGE : (p + 1) * PAGE]
        label = str(chunk[0]) if len(chunk) == 1 else f"{chunk[0]}–{chunk[-1]}"
        active = p == page_idx
        tabs.append(
            {
                "text": f"• {label}" if active else label,
                "callback_data": make_callback(p * PAGE),
                "style": "success" if active else "primary",
            }
        )
    return [tabs[j : j + 4] for j in range(0, len(tabs), 4)]


def quality_rows(film, part, quality):
    code = film["code"]
    options = [
        button(
            "📺",
            quality_name(q),
            f"send:{code}:{part}:{q}",
            "success" if q == quality else "primary",
        )
        for ep, q in film["versions"]
        if ep == part
    ]
    if len(options) <= 1:
        return []
    return [options[j : j + 3] for j in range(0, len(options), 3)]


def episode_rows(film, current, quality, offset=None, *, watched=()):
    numbers = available_parts(film)
    if len(numbers) < 2 or current not in numbers:
        return []
    code = film["code"]
    seen = set(watched or ())
    page_idx = (
        min(max(0, offset // PAGE), (len(numbers) - 1) // PAGE)
        if offset is not None
        else numbers.index(current) // PAGE
    )
    start = page_idx * PAGE
    subset = numbers[start : start + PAGE]
    compact = len(numbers) > 12
    cols = 5 if compact else 3
    buttons = [
        _episode_button(
            str(ep) if compact else f"{ep}-qism",
            f"send:{code}:{ep}:{choose_quality(film, ep, quality)}",
            active=(ep == current),
            seen=(ep in seen),
        )
        for ep in subset
    ]
    rows = [buttons[j : j + cols] for j in range(0, len(buttons), cols)]
    return rows + _range_tabs(
        numbers,
        page_idx,
        lambda target: f"more:{code}:{current}:{max(0, quality)}:{target}",
    )


def deliver(db, api, chat, film, part, quality, *, origin_msg_id=None):
    code = film["code"]
    if [part, quality] not in film["versions"]:
        return False
    item = film.get("_media", {}).get((part, quality)) or db.media(code, part, quality)
    if not item or item["kind"] != "video" or not item["file_id"]:
        return False
    watched = user_watched(db, chat, code, mark=part)
    title = "🎬 " + film["title"][:200]
    if film["episodes"] or part != 1 or len(parts(film)) > 1:
        title += f" · {part}-qism"
    caption = title + "\n🎟 Kod: " + ("3 · 6012" if code == "6012" else code)
    rows = episode_rows(film, part, quality, watched=watched)
    rows.extend(quality_rows(film, part, quality))
    rows.append(HOME)
    if origin_msg_id:
        try:
            api(
                "editMessageReplyMarkup",
                chat_id=chat,
                message_id=origin_msg_id,
                reply_markup={"inline_keyboard": rows},
            )
        except urllib.error.HTTPError as exc:
            if exc.code != 400:
                raise
    try:
        api(
            "sendVideo",
            chat_id=chat,
            caption=caption + " · " + quality_name(quality),
            video=item["file_id"],
            supports_streaming=True,
            reply_markup={"inline_keyboard": rows},
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            return False
        raise
    return True


def dispatch(db, update, admin, api):
    cb = update.get("callback_query")
    if not cb:
        if "message" in update:
            handle(db, update["message"], admin, api)
        return
    try:
        api("answerCallbackQuery", callback_query_id=cb["id"])
    except urllib.error.HTTPError as exc:
        if exc.code != 400:
            raise
    chat = cb.get("message", {}).get("chat", {})
    if chat.get("type") == "private" and chat["id"] == cb["from"]["id"]:
        handle(
            db,
            {
                "chat": chat,
                "from": cb["from"],
                "callback_message_id": cb["message"].get("message_id"),
            },
            admin,
            api,
            cb.get("data", ""),
        )


def manual_caption(msg):
    return bool(
        not msg.get("forward_origin")
        and re.match(r"^[0-9]{1,12}\s+[^\n|]+\|", msg.get("caption", "").strip())
    )


def upload(db, msg, kind):
    if kind != "video":
        return "MP4’ni Telegram galereyasidan video sifatida yuboring. Shunda uni chatda ko‘rish mumkin."
    if msg.get("has_protected_content"):
        return "Bu video himoyalangan."
    caption = msg.get("caption", "").strip()
    if not manual_caption(msg):
        return finish(db, inspect_video(msg), lambda field, reason: PROMPTS[field][0])
    lines = caption.splitlines()
    if not lines:
        return HELP_UPLOAD
    fields = [field.strip() for field in lines[0].split("|")]
    pair = fields[0].split(maxsplit=1)
    if (
        len(pair) != 2
        or not valid_code(pair[0])
        or len(pair[1]) > 150
        or len(fields) > 3
    ):
        return HELP_UPLOAD
    code, title = pair
    code = resolve_code(code)
    q = (
        fields[1].lower().removesuffix("p")
        if len(fields) >= 2
        else str(msg[kind].get("height", 0))
    )
    ep = fields[2].removesuffix("-qism").strip() if len(fields) > 2 else "1"
    if len(fields) < 2 and q not in map(str, QUALITY):
        q = "0"
    if q not in map(str, QUALITY) or not valid_code(ep) or not 1 <= int(ep) <= 99999:
        return HELP_UPLOAD
    if title == "-" and not db.get(code):
        return "Bu kod bo‘sh. Yangi film nomini yozing."
    poster = (
        lines.pop(1).strip()
        if len(lines) > 1 and lines[1].startswith("https://")
        else ""
    )
    state, name = db.upload(
        code,
        title,
        int(ep),
        int(q),
        kind,
        msg[kind]["file_id"],
        poster,
        "\n".join(lines[1:]),
    )
    if state == "mismatch":
        return f"Bu kod band — {name}. Boshqa kod yoki to‘g‘ri nom yozing."
    if state == "exists":
        return duplicate_text(db, code, int(ep), name)
    return f"✅ Qo‘shildi: {code} · {name}\n{ep}-qism · {quality_name(int(q))}"


def handle(db, msg, admin, api, action=""):
    if msg["chat"]["type"] != "private":
        return
    chat = msg["chat"]["id"]
    if msg.get("from", {}).get("id") != chat or msg.get("from", {}).get("is_bot"):
        return
    staff = admin if isinstance(admin, Staff) else Staff(admin)
    owner = chat == staff.owner
    editor = staff.editor(chat)
    text = msg.get("text", "").strip()
    cmd = text.partition(" ")[0].split("@")[0]

    cb_msg_id = msg.get("callback_message_id")

    def say(body, rows=None):
        api(
            "sendMessage",
            chat_id=chat,
            text=body,
            reply_markup={"inline_keyboard": rows or [HOME]},
        )

    def replace_markup(rows, fallback_text=None):
        if cb_msg_id:
            try:
                api(
                    "editMessageReplyMarkup",
                    chat_id=chat,
                    message_id=cb_msg_id,
                    reply_markup={"inline_keyboard": rows},
                )
                return True
            except urllib.error.HTTPError as exc:
                if exc.code == 400:
                    if "not modified" in exc.read().decode("utf-8", "ignore").lower():
                        return True
                else:
                    raise
        if fallback_text is not None:
            say(fallback_text, rows)
        return False

    def upload_result(body):
        say(body, [panel_button(owner), HOME])

    reply = msg.get("reply_to_message") or {}
    if (
        editor
        and not action
        and not msg.get("forward_origin")
        and text
        and (not cmd.startswith("/") or cmd == "/cancel")
        and reply.get("message_id")
        and reply.get("text", "").startswith(QUESTION + "\n")
    ):
        return intake(db, msg, api, upload_result)

    if cmd in ("/start", "/stop"):
        subscribe(db, chat, cmd == "/start")
        if cmd == "/stop":
            return say(
                "Xabarlar to‘xtatildi. Qayta obuna bo‘lish uchun /start yuboring."
            )
    if (
        cmd in ("/broadcast", "/cancel", "/owner", "/stats")
        or action.startswith("cast:")
        or action in ("stats", "accounts")
    ):
        if not owner:
            return say("🔒 Faqat owner uchun.")
        if cmd == "/owner":
            action = "admin"
        if cmd == "/stats":
            action = "stats"
        if action == "accounts":
            linked = "Ulangan" if ready(db, staff) else "QR orqali ulash kerak"
            other = secondary(db, staff)
            third = tertiary(db, staff)
            admins = ", ".join(map(str, staff.all_admins())) or "—"
            label = "Adminlar" if len(staff.all_admins()) > 1 else "Admin"
            return say(
                f"👑 Owner · {staff.owner}\n📝 {label} · {admins}\n📥 Manba · {SOURCE}\nTelegram · {linked}\nIkkinchi import hisobi · {other.admin if other else 'Ulanmagan'}\nUchinchi hisob (kinolar.tv) · {third.admin if third else 'Ulanmagan'}\n\n1-hisob: ImportSetup.cmd\n2-hisob: ImportSecond.cmd\n3-hisob (kinolar.tv): ImportThird.cmd",
                [panel_button(True), HOME],
            )
        if action == "stats":
            stats = db.counts()
            return say(
                f"🏆 Statistika\nObunachilar · {audience(db)}\nKatalog · {stats['total']}\nVideoli nomlar · {stats['ready']}\nVideolar · {stats['files']}",
                [panel_button(True), HOME],
            )
    if (
        owner
        and not msg.get("forward_origin")
        and announcement(db, chat, cmd, text, action, say)
    ):
        return
    deep = re.fullmatch(r"/start f([0-9]{1,12})_([0-9]{1,5})_(link|[0-9]{1,4})", text)
    if deep:
        action = "send:" + ":".join(deep.groups())
    elif cmd == "/start" or action == "home":
        return say(
            "🎬 Assalomu alaykum! Men Globus Media botiman.\n\n"
            "❄️ Qish oqshomi uchun kino tanlaymizmi? Mini App’da posterlarni varaqlang "
            "yoki menga kino kodi yoki nomini yozing.\n\n"
            "📺 «Botdagi videolar» bo‘limidan kino tanlang. Uni shu chatda ko‘rishingiz mumkin.\n\nXabarlardan chiqish — /stop.",
            menu(owner, editor),
        )
    if cmd == "/id" or action == "id":
        return say(f"🪪 Telegram ID raqamingiz: {chat}")
    if cmd == "/help" or action in ("help", "search"):
        return say(
            "🔎 Kino nomini yoki kodini yuboring. Masalan, 9262 yoki Qorbobo.\n"
            "Serial bo‘lsa, kerakli qism va mavjud sifatni tanlang.",
            app_button() + [HOME],
        )
    kind = next((k for k in ("video", "document") if k in msg), None)
    if action.startswith("direct:") or cmd == "/direct":
        if not owner:
            return say("🔒 Kinolar.tv (3-hisob) yuklashni faqat owner boshqaradi.")
        op = (
            (action.partition(":")[2] or text.partition(" ")[2] or "status")
            .strip()
            .lower()
        )
        if op not in {"status", "start", "stop", "retry"}:
            return say("/direct yoki /direct start | stop | retry")
        third = tertiary(db, staff)
        stats = direct_control(db, "status" if not third and op == "start" else op)
        if op in ("start", "retry") and third and callable(db.wake_direct):
            db.wake_direct()
        state = (
            "Sozlanmagan"
            if not third
            else ("Ishlamoqda" if stats["enabled"] else "To‘xtagan")
        )
        note = (
            "3-hisobni ulash uchun kompyuterda ImportThird.cmd faylini oching. U 1- va 2-hisoblarga aralashmaydi."
            if not third
            else "Faqat kinolar.tv dan bazada yo‘q filmlarni 480p va 720p qilib yuklaydi. 1- va 2-hisoblarga aralashmaydi."
        )
        return say(
            f"🎬 Kinolar.tv (3-hisob) · {state}\n"
            f"3-hisob · {third.admin if third else 'Ulanmagan'}\n"
            f"Navbatda — {stats['pending']}\n"
            f"Yuklandi — {stats['done']}\n"
            f"O‘tkazildi — {stats['skipped']}\n"
            f"Xato — {stats['errors']}\n"
            + (f"Hozir — {stats['current']}\n" if stats.get("current") else "")
            + (f"{stats['reason']}\n" if stats.get("reason") else "")
            + "\n"
            + note,
            [
                [
                    button("✅", "Boshlash", "direct:start", "success"),
                    button("❗️", "To‘xtatish", "direct:stop", "danger"),
                ],
                [button("🔎", "Holatni yangilash", "direct:status")],
                [button("📝", "Xatolarni qayta urinish", "direct:retry")],
                panel_button(True),
                HOME,
            ],
        )
    if action.startswith("import:") or cmd == "/import":
        if not owner:
            return say(
                "🔒 Avto yuklashni faqat owner boshqaradi. Oddiy admin uchun yopiq."
            )
        op = action.partition(":")[2] or text.partition(" ")[2] or "status"
        if gap_page := re.fullmatch(r"gaps(?::([0-9]{1,5}))?", op):
            page_no = int(gap_page[1] or 0)
            rows = ImportQueue(db).gaps(page_no * 10)
            lines = [
                f"🔎 Bo‘sh kodlar va yetishmayotgan qismlar · {page_no + 1}-sahifa"
            ]
            for row in rows[:10]:
                detail = (
                    "Video yo‘q"
                    if row["empty"]
                    else "Qism yetishmaydi · "
                    + ", ".join(map(str, row["missing"][:8]))
                    + ("…" if len(row["missing"]) > 8 else "")
                )
                if row["retry_at"]:
                    detail += " · qayta so‘raladi"
                elif row["state"] == "review":
                    detail += " · qo‘lda tekshiring"
                lines.append(f"{row['code']} — {row['title'][:70]}\n{detail}")
            if not rows:
                lines.append("Bu sahifada bo‘sh kod qolmadi.")
            nav = []
            if page_no:
                nav.append(button("👈", "Oldingi", f"import:gaps:{page_no - 1}"))
            if len(rows) > 10:
                nav.append(button("👉", "Keyingi", f"import:gaps:{page_no + 1}"))
            return say(
                "\n\n".join(lines),
                ([nav] if nav else [])
                + [[button("🔎", "Import holati", "import:status")]],
            )
        if op not in {"status", "start", "stop", "retry"}:
            return say("/import yoki /import stop")
        missing = not staff.admin or (embedded() and not ready(db, staff))
        stats = ImportQueue(db).control("status" if missing and op == "start" else op)
        if op == "start" and not missing and callable(db.wake_import):
            db.wake_import()
        state = "Ishlashga ruxsat berilgan" if stats["enabled"] else "To‘xtagan"
        other = secondary(db, staff)
        note = (
            "Har bir hisob alohida kod oladi. Cheklov faqat o‘sha hisobga tegishli."
            if other
            else f"Import admin hisobidan {SOURCE} ga kodlarni yuboradi. Faqat ruxsatli katalog uchun boshlang."
        )
        if missing:
            state = "Sozlanmagan"
            note = "Admin Telegram’ini ulash uchun kompyuterda ImportSetup.cmd faylini oching. QR kodni admin telefonidan skanerlang. Parolni chatga yozmang."
        checks = stats.get("source_checks") or {}
        timers = stats.get("slot_waits") or {}
        for slot, seconds in timers.items():
            if seconds:
                note += f"\n⏳ {slot}-hisob · {seconds // 60} daqiqa {seconds % 60} soniya · tekshirildi {checks.get(slot, '—')}"
        waiting = (
            "Qayta tekshiruvgacha"
            if stats.get("notice_kind") in ("estimate", "silent")
            else "Kutish"
        )
        return say(
            f"📥 Import · {state}\n{SOURCE}\n1-hisob · {staff.admin or '—'}\n2-hisob · {other.admin if other else 'Ulanmagan'}\n"
            f"Navbatda — {stats['pending']}\nHisob → kod — {stats['active'] or '—'}\n"
            f"Yakunlandi — {stats['done']}\nTekshirish kerak — {stats['review']}\n"
            f"Bo‘sh kodlar — {stats.get('empty', '—')}\nQismi yetishmaydi — {stats.get('partial', '—')}\n"
            f"Qayta so‘raladi — {stats.get('scheduled', '—')}\n"
            f"Jami videolar — {stats['files']}\n"
            + f"Kodlar oralig‘i — {stats.get('request_gap', 10)} soniya\nTugmalar oralig‘i — {BUTTON_GAP} soniya\n"
            + (
                f"⏳ {waiting} — {stats['delay'] // 60} daqiqa {stats['delay'] % 60} soniya\n"
                f"Chat tekshiruvi (Toshkent)\n1 · {checks.get('1', '—')}\n2 · {checks.get('2', '—')}\n"
                if stats["delay"]
                else ""
            )
            + stats["reason"]
            + "\n\n"
            + note,
            [
                [
                    button("✅", "Boshlash", "import:start", "success"),
                    button("❗️", "To‘xtatish", "import:stop", "danger"),
                ],
                [button("🔎", "Holatni yangilash", "import:status")],
                [button("🎬", "Bo‘sh kodlar va qismlar", "import:gaps")],
                [button("📝", "Xatolarni navbatga qaytarish", "import:retry")],
                panel_button(True),
                HOME,
            ],
        )
    if (
        cmd in ("/admin", "/delete", "/bind")
        or action in ("admin", "add", "delete", "bindhelp")
        or kind
    ):
        if not editor:
            if (
                kind == "video"
                and msg.get("forward_origin")
                and not msg.get("has_protected_content")
            ):
                # The optional account can forward videos only for its assigned job.
                rows = db.read(
                    """SELECT q.code FROM gm_import_secondary s
                     JOIN gm_import_control c ON c.id=1
                     JOIN gm_import_queue q ON q.runner=c.lease AND q.slot=2
                     WHERE s.owner_id=%s AND s.admin_id=%s AND q.state='running'
                     AND c.expires>now()""",
                    (staff.owner, chat),
                )
                if rows:
                    video = msg["video"]
                    try:
                        key = parse_video(
                            msg.get("caption", ""),
                            video.get("height"),
                            db.get,
                            width=video.get("width"),
                            filename=video.get("file_name"),
                            by_title=db.code_for_title,
                        )
                    except ValueError:
                        key = None
                    if key and key.code == rows[0]["code"]:
                        db.attach_video(
                            key.code, key.episode, key.quality, video["file_id"]
                        )
                        return
            return say("🔒 Bu bo‘lim faqat admin uchun.")
        if action == "bindhelp":
            return say(
                "Videoni forward qiling. Bot kodni so‘rasa, savolga raqam bilan javob bering. Qo‘lda biriktirish uchun videoga /bind 9247 12 406p deb javob yozing.",
                [panel_button(owner), HOME],
            )
        if cmd == "/bind":
            reply = msg.get("reply_to_message", {})
            args = text.split()
            if (
                "video" not in reply
                or reply.get("has_protected_content")
                or len(args) not in (2, 3, 4)
                or not valid_code(args[1])
                or (
                    len(args) >= 3
                    and (not valid_code(args[2]) or not 1 <= int(args[2]) <= 99999)
                )
            ):
                return say(
                    "Videoga javob qilib /bind 3 4 yozing. 3 — kino kodi, 4 — qism. Sifat bilan /bind 3 4 720p. Film uchun /bind 9262 yetarli."
                )
            ep = int(args[2]) if len(args) >= 3 else 1
            video = reply["video"]
            if len(args) == 4:
                label = args[3].lower().removesuffix("p")
                if label not in map(str, QUALITY):
                    return say("Sifatni raqam bilan yozing. Masalan, 480p yoki 720p.")
                quality = int(label)
            else:
                try:
                    quality = video_quality(
                        reply.get("caption", ""),
                        video.get("height"),
                        video.get("width"),
                        video.get("file_name"),
                    )
                except ValueError:
                    return say(
                        f"Sifatni ham kiriting. Masalan, /bind {args[1]} {ep} 720p"
                    )
            result = upload(
                db,
                {"video": video, "caption": f"{args[1]} - | {quality}p | {ep}"},
                "video",
            )
            if reply.get("message_id") and result.startswith("✅"):
                db.drop_question(chat, reply["message_id"])
            return upload_result(result)
        if kind == "video" and not manual_caption(msg):
            return intake(db, msg, api, upload_result)
        if kind:
            return upload_result(upload(db, msg, kind))
        if action == "add":
            return say(HELP_UPLOAD, [panel_button(owner), HOME])
        if action == "delete" or cmd == "/delete":
            code = text.partition(" ")[2]
            if not valid_code(code):
                return say(
                    "Barcha qism va sifatlarni o‘chirish uchun /delete 10001 yozing."
                )
            count = db.delete(resolve_code(code))
            return say(f"O‘chirilgan videolar soni: {count}")
        stats = db.counts()
        title = "👑 Owner menyusi" if owner else "📝 Admin menyusi"
        return say(
            f"{title}\n🎬 Katalog · {stats['total']}\n📺 Videolar · {stats['files']}",
            panel(owner),
        )
    if action == "random" or cmd == "/random":
        rows = db.list("random", limit=1)
        if not rows:
            return say("Hozircha tomosha qilish uchun video yuklanmagan.")
        text = rows[0]["code"]
    page_action = re.fullmatch(
        r"more:([0-9]{1,12}):([0-9]{1,5}):([0-9]{1,4}):([0-9]{1,5})", action
    )
    if page_action:
        film = db.get(page_action[1])
        part, pref, offset = map(int, page_action.groups()[1:])
        if (
            not film
            or part not in available_parts(film)
            or offset >= len(available_parts(film))
        ):
            return say("Sahifa topilmadi.")
        watched = user_watched(db, chat, film["code"])
        rows = (
            episode_rows(film, part, pref, offset, watched=watched)
            + quality_rows(film, part, pref)
            + [HOME]
        )
        return replace_markup(rows, f"🎬 {film['title']} · Qismni tanlang.")
    match = re.fullmatch(
        r"(play|parts|pick|send):([0-9]{1,12})(?::([0-9]{1,5}))?(?::(link|[0-9]{1,4}))?",
        action,
    )
    if match:
        text = match[2]
    if valid_code(text):
        film = db.get(text)
        if not film:
            return say("Kino topilmadi.")
        code = film["code"]
        episodes = available_parts(film)
        if not episodes:
            if not editor:
                return say(
                    "Bu kod uchun video hali mavjud emas.",
                    [[button("📺", "Botdagi videolar", "ready:0", "success")], HOME],
                )
            note = f"🎬 {film['title']}\nVideo hali yuklanmagan."
            if editor:
                note += f"\n\nVideoni izohi bilan forward qiling. Kod topilmasa, videoga javob qilib /bind {text} 1 yozing."
            return say(
                note, [[button("📺", "Botdagi videolar", "ready:0", "success")], HOME]
            )
        part = episodes[0]
        if match and match[1] == "send" and match[3] and match[4]:
            requested = int(match[3])
            if not deliver(
                db,
                api,
                chat,
                film,
                requested,
                choose_quality(film, requested)
                if match[4] == "link"
                else int(match[4]),
                origin_msg_id=cb_msg_id,
            ):
                return say("Bu tanlov mavjud emas.")
            return
        heading = f"🎬 {film['title']}\n🎟 Kod: {code}"
        if match and match[1] == "pick" and match[3]:
            part = int(match[3])
            if part not in episodes:
                return say("Qism topilmadi.")
        elif len(episodes) > 1 and match and match[1] == "parts":
            i = int(match[3]) if match and match[1] == "parts" and match[3] else 0
            page_idx = min(max(0, i // PAGE), (len(episodes) - 1) // PAGE)
            subset = episodes[page_idx * PAGE : (page_idx + 1) * PAGE]
            compact = len(episodes) > 12
            cols = 5 if compact else 3
            watched = user_watched(db, chat, code)
            btns = [
                _episode_button(
                    str(p) if compact else f"{p}-qism",
                    f"pick:{code}:{p}",
                    seen=(p in watched),
                )
                for p in subset
            ]
            rows = [btns[j : j + cols] for j in range(0, len(btns), cols)]
            rows.extend(
                _range_tabs(
                    episodes,
                    page_idx,
                    lambda target: f"parts:{code}:{target}",
                )
            )
            return replace_markup(
                rows + app_button(code) + [HOME],
                heading + "\nQismni tanlang.",
            )
        qs = [q for ep, q in film["versions"] if ep == part]
        if len(qs) <= 1 or not (match and match[1] == "pick"):
            if not deliver(db, api, chat, film, part, choose_quality(film, part)):
                return say("Bu qism hozircha mavjud emas.")
            return
        return say(
            heading + f"\n{part}-qism uchun sifatni tanlang.",
            [
                [button("📺", quality_name(q), f"send:{code}:{part}:{q}", "success")]
                for q in qs
            ]
            + [HOME],
        )
    page = re.fullmatch("(page|ready|popular):([0-9]{1,5})", action)
    section = page[1] if page else "page"
    number = int(page[2]) if page else 0
    query = "" if cmd == "/list" or page else text[:120]
    found = db.list("all" if section == "page" else section, query, number * 10, 11)
    if not found:
        return say(
            "Hozircha video yuklanmagan."
            if section == "ready"
            else "Kino topilmadi. Boshqa nom yozing."
        )
    buttons = [
        [
            button(
                "📺" if f["ready"] else "🎬",
                f"{f['code']} · {f['title'][:40]}",
                "play:" + f["code"],
            )
        ]
        for f in found[:10]
    ]
    nav = []
    if number:
        nav.append(button("👈", "Oldingi", f"{section}:{number - 1}"))
    if not query and len(found) > 10:
        nav.append(button("👉", "Keyingi", f"{section}:{number + 1}"))
    if nav:
        buttons.append(nav)
    say(
        (
            "🔎 Qidiruv natijalari"
            if query
            else "🏆 Ko‘p ko‘rilganlar · UZMOVi"
            if section == "popular"
            else f"🎬 Katalog · {number + 1}-sahifa"
        )
        + "\n\n"
        + "\n".join(f"{f['code']} — {f['title'][:140]}" for f in found[:10]),
        buttons + [HOME],
    )


def run(db, api):
    admin = db.staff or Staff(owner_id())
    poll(api, lambda update: dispatch(db, update, admin, api))


if __name__ == "__main__":
    from server import main

    main()

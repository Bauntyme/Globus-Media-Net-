"""Private, per-message video intake shared by the owner and video admin."""

import re

from catalog import normalize, resolve_code, valid_code
from media_import import (
    CODE,
    PART,
    PIXELS,
    QUALITY,
    caption_title,
    episode_number,
    fields,
    video_quality,
)

QUESTION = "🎞 Video qo‘shish"
PROMPTS = {
    "code": ("Kino kodini yozing. Masalan, 9247.", "Kino kodi"),
    "title": ("Bu yangi kod. Kino nomini yozing.", "Kino nomi"),
    "episode": ("Nechanchi qism? Faqat raqam yozing.", "Masalan, 5"),
    "quality": (
        "Sifatlar bir-biriga mos kelmadi. Kerakli sifatni yozing.",
        "Masalan, 720p",
    ),
}


def quality_name(q):
    return str(q) + "p" if q else "Asl sifat"


def metadata(header, about):
    info = {"about": about} if about else {}
    facts = {}
    for key, label in (
        ("Yili", "yili?|sanasi"),
        ("Janr", "janr(?:i|lar)?"),
        ("Davlati", "davlati?|mamlakat(?:i)?"),
        ("Tili", "tili?"),
        ("Davomiyligi", "davomiyligi"),
    ):
        match = re.search(rf"(?im)^\W*(?:{label})\s*[:–—-]\s*([^\n@#]+)", header)
        if match and not re.search(r"https?://|t\.me/", match[1]):
            facts[key] = match[1].strip()[:100]
    if "Yili" not in facts:
        year = re.search(
            r"(?<!\d)(?:19|20)\d{2}\b", CODE.sub("", header.split("\n")[0])
        )
        if year:
            facts["Yili"] = year[0]
    if facts:
        info["facts"] = facts
    if facts.get("Janr"):
        info["genres"] = [
            g.strip() for g in re.split(r"[,/]", facts["Janr"]) if g.strip()
        ]
    return info


def title_hint(header):
    title = caption_title(header)
    if not title:
        first = header.strip().partition("\n")[0]
        if re.search(
            r"(?i)https?://|@\w+|^\W*(?:kod|sifat|serial|qism|janr|yili|tili|davlati)\s*[:№-]",
            first,
        ):
            return ""
        title = re.sub(r"^\W+", "", first)
    title = CODE.sub("", PIXELS.sub("", PART.sub("", title))).strip(" ·|.,()_-–—")
    title = re.sub(r"\s+[(\[]?(?:19|20)\d{2}[\])]?$", "", title).strip()
    if not title or len(title) > 150 or not any(ch.isalpha() for ch in title):
        return ""
    return title


def inspect_video(msg):
    video = msg["video"]
    name = video.get("file_name") or ""
    header, about, codes, file_text = fields(msg.get("caption") or "", name)
    code = next(iter(codes)) if len(codes) == 1 else None
    try:
        ep = episode_number(header, file_text)
    except ValueError:
        ep = None
        header += "\nqism"
    try:
        quality = video_quality(
            header, video.get("height"), video.get("width"), name, allow_original=True
        )
    except ValueError:
        quality = None
    return {
        "file_id": video["file_id"],
        "code": code if valid_code(code) else None,
        "title": title_hint(header),
        "episode": ep,
        "quality": quality,
        "serial": bool(
            re.search(
                r"(?i)\b(?:serial|qism|fasl|mavsum|сериал|серия)\b",
                header + " " + file_text,
            )
        ),
        "info": metadata(header, about),
    }


def ask(db, chat, original, draft, field, api, reason=""):
    draft["waiting"] = field
    prompt, placeholder = PROMPTS[field]
    details = [
        draft["title"] or "Video",
        draft["code"] and "#" + draft["code"],
        draft["episode"] and f"{draft['episode']}-qism",
        quality_name(draft["quality"]) if draft["quality"] is not None else "",
    ]
    message = QUESTION + "\n" + " · ".join(filter(None, details)) + "\n\n"
    if reason:
        message += reason + "\n"
    message += prompt + "\nShu xabarga javob bering. Bekor qilish uchun «bekor» yozing."
    sent = api(
        "sendMessage",
        chat_id=chat,
        text=message,
        reply_parameters={"message_id": original, "allow_sending_without_reply": True},
        reply_markup={"force_reply": True, "input_field_placeholder": placeholder},
    )
    db.save_question(chat, sent["message_id"], original, draft)


def read_answer(draft, text):
    key = draft["waiting"]
    if key == "code":
        match = re.fullmatch(r"#?([0-9]{1,12})(?:\s+(.{1,150}))?", text)
        if not match:
            return False
        draft["code"] = resolve_code(match[1])
        draft["confirmed"] = True
        if match[2]:
            draft["title"] = match[2].strip()
    elif key == "title":
        if (
            not 1 <= len(text) <= 150
            or "\n" in text
            or not any(c.isalpha() for c in text)
        ):
            return False
        draft["title"] = text
    elif key == "episode":
        match = re.fullmatch(r"([0-9]{1,5})(?:\s*-?\s*qism)?", text, re.IGNORECASE)
        if not match or not int(match[1]):
            return False
        draft["episode"] = int(match[1])
    elif key == "quality":
        q = text.lower().removesuffix("p")
        if q not in map(str, QUALITY):
            return False
        draft["quality"] = int(q)
    return True


def duplicate_text(db, code, ep, name):
    db.invalidate(code)
    film = db.get(code)
    label = f"📺 Avval qo‘shilgan · {code} · {name}"
    if ep == 1 and not (film and (film.get("episodes") or film.get("parts"))):
        return label
    present = {n for n, _ in film["versions"]} if film else set()
    following = ep + 1
    while following in present:
        following += 1
    return f"{label}\n{ep}-qism bazada bor. {following}-qismni yuboring."


def finish(db, draft, ask_for):
    code = draft["code"]
    title = draft["title"]
    if not code:
        match = db.code_for_title(normalize(title)) if title else None
        suggestion = f"Katalogda «{title}» kodi {match}." if valid_code(match) else ""
        return ask_for("code", suggestion)
    film = db.get(code)
    if not draft.get("confirmed") and title:
        other = (
            db.code_for_title(normalize(title))
            if not film or normalize(film["title"]) != normalize(title)
            else None
        )
        if valid_code(other) and other != code:
            draft["code"] = None
            return ask_for(
                "code", f"Izohdagi kod {code}, katalogdagi nomga mos kod {other}."
            )
    if not film and not title:
        return ask_for("title", "")
    if not draft["episode"] and (
        draft["serial"] or film and (film.get("episodes") or film.get("parts"))
    ):
        return ask_for("episode", "")
    ep = draft["episode"] or 1
    q = draft["quality"]
    if q is None:
        return ask_for("quality", "")
    if film:
        state, name = db.attach_video(code, ep, q, draft["file_id"])
    else:
        state, name = db.upload(code, title, ep, q, "video", draft["file_id"])
    if state in ("mismatch", "missing"):
        draft["code"] = None
        return ask_for("code", "Katalog o‘zgardi. Kodni aniqlashtiring.")
    if state == "added" and draft["info"]:
        db.fill_video_info(code, draft["info"])
    if state == "exists":
        return duplicate_text(db, code, ep, name)
    label = "✅ Qo‘shildi"
    return f"{label} · {code} · {name}\n{ep}-qism · {quality_name(q)}"


def intake(db, msg, api, say):
    chat = msg["chat"]["id"]
    original = msg.get("message_id")
    text = msg.get("text", "").strip()
    reply = msg.get("reply_to_message") or {}
    old = None
    if "video" in msg:
        if msg.get("has_protected_content"):
            return say("Bu video himoyalangan.")
        draft = inspect_video(msg)
    else:
        old = reply["message_id"]
        row = db.take_question(chat, old)
        if not row:
            return say(
                "Bu savol yopilgan yoki muddati tugagan. Kerak bo‘lsa, videoni qayta yuboring."
            )
        original, draft = row["video_id"], row["draft"]
        if text.lower() in ("bekor", "/cancel"):
            return say("Video qo‘shish bekor qilindi.")

    def request(field, reason):
        if original:
            return ask(db, chat, original, draft, field, api, reason)
        return PROMPTS[field][0]

    try:
        if old and not read_answer(draft, text):
            return request(draft["waiting"], "Javobni tekshiring.")
        result = finish(db, draft, request)
    except Exception:
        if old:
            db.save_question(chat, old, original, draft)
        raise
    if result:
        return say(result)

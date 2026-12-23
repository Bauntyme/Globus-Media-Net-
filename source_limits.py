"""Recognise source bot warnings, including alerts returned by inline buttons."""

import re
import time
import unicodedata
from datetime import datetime

WARNING = re.compile(
    r"лимит|ограничени|повторите попытку|слишком часто|антифлуд|доступ через|"
    r"лимитга|кутинг|чеклов|cheklov|cheklang|qolgan vaqt|осталось|"
    r"\blimit(?!less)\w*|rate[\s_-]*limit|too many (?:requests|attempts)|flood[_ ]?wait|retry after|"
    r"(?:so.?(?:rov|rash)|yuklash|kunlik|soatlik|download).{0,24}(?:limit|cheklov)|"
    r"(?:ko.?p|tez.tez|ortiqcha).{0,20}(?:so.?rov|yukla)|"
    r"limit\w* (?:tugadi|osh|toldi|to.ldi|yakun|exceeded)|"
    r"слишком (?:много|часто)|превышен.{0,12}лимит|ограничен[аиоы]|"
    r"vaqtincha (?:blok|chekla)|(?:daqiqa|minut|soniya|soat)(?:dan)? (?:so.ng|keyin)|(?:yana|qayta) urin\w*|"
    r"kut(?:ing|ish|ib tur)|ожидайте|подождите|повторите через|please wait|try again",
    re.IGNORECASE,
)
UNITS = re.compile(
    r"(?<!\d)(\d{1,6})\s*(kun|day|день|дня|дней|soat|hour|час|h\b|"
    r"min|daq|дақ|мин|m\b|soniya|сония|sek|sec|сек|s\b)",
    re.IGNORECASE,
)
CLOCK = re.compile(r"(?<![\d:])(?:(\d{1,3}):)?(\d{1,2}):([0-5]\d)(?![\d:])")
PREPARING = re.compile(
    r"файл е[щш][её] готовится|fayl (?:hali )?tayyorlanmoqda|"
    r"серия е[щш][её] готовится|qism (?:hali )?tayyorlanmoqda|"
    r"tayyor\s*emas|yuklanmagan|не\s+готов|tez kunda",
    re.IGNORECASE,
)


class SourceCooldown(RuntimeError):
    def __init__(self, seconds, estimated=False):
        self.estimated = estimated
        self.seconds = seconds
        super().__init__(f"Manba cheklovi · {seconds} soniya kuting")


class FilePreparing(RuntimeError):
    pass


def warning_seconds(text, *, fallback=55 * 60):
    if not isinstance(text, str):
        return 0
    text = "".join(
        c
        for c in unicodedata.normalize("NFKC", text)
        if unicodedata.category(c) != "Cf"
    )
    if re.search(
        r"\b(?:no limits?|unlimited|limit yo.?q|cheklov (?:yo.?q|olib tashlandi)|без ограничений|лимит снят|лимит обновл[её]н)\b",
        text,
        re.IGNORECASE,
    ):
        return 0
    if not WARNING.search(text):
        return 0
    # A film description can contain words like "kuting". Avoid treating a
    # poster or a normal loading notification as an hour-long restriction.
    seconds = 0
    for number, unit in UNITS.findall(text.casefold()):
        factor = (
            86400
            if unit.startswith(("kun", "day", "д"))
            else 3600
            if unit.startswith(("soat", "h", "ч"))
            else 60
            if unit.startswith(("m", "daq", "м", "дақ"))
            else 1
        )
        seconds += int(number) * factor
    for h, m, s in CLOCK.findall(text):
        seconds = max(seconds, int(h or 0) * 3600 + int(m) * 60 + int(s))
    if not seconds and not re.search(
        r"limit|лимит|ограничени|chekl|чеклов|blok|flood|too many|слишком|ko.?p.{0,15}so.?rov",
        text,
        re.IGNORECASE,
    ):
        return 0
    return (seconds or fallback) + 10 if seconds or fallback else 0


def check_replies(messages, *, history=False):
    # Telegram returns newest first. An updated countdown replaces older estimates.
    latest = None
    newest_video = 0
    for msg in messages:
        if getattr(msg, "out", False):
            continue
        sent = getattr(msg, "date", None)
        if getattr(msg, "video", False) and isinstance(sent, datetime):
            newest_video = max(newest_video, sent.timestamp())
        text = getattr(msg, "raw_text", "") or ""
        if not isinstance(text, str):
            continue
        if getattr(msg, "video", False) or getattr(msg, "photo", False):
            # Film lengths in poster captions are not countdowns.
            lines = text.splitlines()
            start = next(
                (i for i, line in enumerate(lines) if WARNING.search(line)), None
            )
            if start is None:
                continue
            text = "\n".join(lines[start : start + 2])
        seconds = warning_seconds(text)
        if not seconds:
            continue
        date = getattr(msg, "edit_date", None) or getattr(msg, "date", None)
        if history and not isinstance(date, datetime):
            continue
        timestamp = date.timestamp() if isinstance(date, datetime) else time.time()
        if latest is None or timestamp > latest[0]:
            latest = (timestamp, seconds, not warning_seconds(text, fallback=0))
    if latest:
        timestamp, seconds, estimated = latest
        if estimated and newest_video > timestamp:
            return newest_video
        remaining = seconds - max(0, round(time.time() - timestamp))
        if remaining > 0:
            raise SourceCooldown(remaining, estimated)
    return newest_video


def click_checked(button):
    answer = button.click()
    body = getattr(answer, "message", None)
    seconds = warning_seconds(body)
    if (
        not seconds
        and isinstance(body, str)
        and re.search(r"⚠|⏳|🚫|🕒", body)
        and CLOCK.search(body)
    ):
        body = "Rate limit " + body
        seconds = warning_seconds(body)
    if seconds:
        raise SourceCooldown(seconds, not warning_seconds(body, fallback=0))
    if isinstance(body, str) and PREPARING.search(body):
        raise FilePreparing(body)
    return isinstance(body, str) and bool(body.strip())

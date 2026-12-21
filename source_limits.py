"""Recognise source bot warnings, including alerts returned by inline buttons."""

import math
import re
import time
from datetime import datetime

WARNING = re.compile(
    r"\blimit\b|rate[\s_-]*limit|too many (?:requests|attempts)|flood[_ ]?wait|retry after|"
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
    r"min|daq|мин|m\b|soniya|sek|sec|сек|s\b)",
    re.IGNORECASE,
)
CLOCK = re.compile(r"(?<![\d:])(?:(\d{1,3}):)?(\d{1,2}):([0-5]\d)(?![\d:])")


class SourceCooldown(RuntimeError):
    def __init__(self, seconds):
        self.seconds = seconds
        super().__init__(f"Manba cheklovi · {seconds} soniya kuting")


def warning_seconds(text):
    if not isinstance(text, str) or not WARNING.search(text):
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
            if unit.startswith(("m", "daq", "м"))
            else 1
        )
        seconds += int(number) * factor
    for h, m, s in CLOCK.findall(text):
        seconds = max(seconds, int(h or 0) * 3600 + int(m) * 60 + int(s))
    if not seconds and not re.search(
        r"limit|лимит|chekla|blok|flood|too many|слишком|ko.?p.{0,15}so.?rov",
        text,
        re.IGNORECASE,
    ):
        return 0
    return (seconds or 55 * 60) + 10


def check_replies(messages):
    longest = 0
    for msg in messages:
        if (
            msg.out
            or msg.video
            or (
                getattr(msg, "photo", False)
                and not re.search(
                    r"rate[ _-]*limit|too many|cheklov",
                    msg.raw_text or "",
                    re.IGNORECASE,
                )
            )
        ):
            continue
        seconds = warning_seconds(msg.raw_text)
        if not seconds:
            continue
        date = getattr(msg, "edit_date", None) or getattr(msg, "date", None)
        if isinstance(date, datetime):
            seconds -= max(0, math.floor(time.time() - date.timestamp()))
        longest = max(longest, seconds)
    if longest:
        raise SourceCooldown(longest)


def click_checked(button):
    answer = button.click()
    seconds = warning_seconds(getattr(answer, "message", None))
    if seconds:
        raise SourceCooldown(seconds)

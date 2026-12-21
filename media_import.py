"""Parse Telegram video captions. Never fetch the file or follow caption links."""

import re
import unicodedata
from dataclasses import dataclass

from catalog import normalize, resolve_code, valid_code

SOURCE = "@Zakirovs_ai"
QUALITY = (0, 144, 240, 360, 404, 406, 480, 540, 720, 1080, 1440, 2160)

CODE = re.compile(
    r"(?<!\w)(?:kino\s*)?(?:kod(?:i)?|код)\s*[:=#№–—-]?\s*([0-9]+)\b", re.IGNORECASE
)
URL_CODE = re.compile(
    r"https?://(?:www\.)?uzmovi\.net/(?:[\w-]+/)*([0-9]+)-", re.IGNORECASE
)
PIXELS = re.compile(r"(?<!\d)([0-9]{2,5})\s*[pр](?![^\W_])", re.IGNORECASE)
NAME = re.compile(r"(?im)^\W*nomi\s*:\s*([^\n#]+)")
PART = re.compile(
    r"(?<!\w)([0-9]+)\s*[-–—.]?\s*(?:qism|қисм|серия)\b"
    r"|\b(?:qism(?:i)?|қисм|серия|ep(?:isode)?)\s*[:=#–—-]?\s*([0-9]+)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class VideoKey:
    code: str
    episode: int
    quality: int


def source_title(text):
    """Extract the title from a Premium caption, excluding its search suffix."""
    match = NAME.search(text)
    if not match:
        return ""
    line = re.sub(
        r"\s*\(\s*\d+\s*[-–]?\s*qism\s*\).*", "", match[1], flags=re.IGNORECASE
    )
    name = re.split(
        r"\s+(?:premyera\b|(?:serial\s+)?barcha\s+qismlari\b|uzbek\s+o.zbek\b|o.zbek\s+tilida\b|onlayn\s+ko.rish\b)",
        line,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    return normalize(name.strip(" -–—"))


def video_quality(text, height, width=None, filename="", *, allow_original=False):
    qualities = set(PIXELS.findall(text)) or set(PIXELS.findall(filename or ""))
    if len(qualities) > 1:
        raise ValueError("Izohda bir nechta sifat ko‘rsatilgan.")
    if qualities:
        quality = int(qualities.pop())
        if quality not in QUALITY or not quality:
            raise ValueError("Sifat aniqlanmadi.")
        return quality
    # Width survives a cinematic crop. Never treat width alone as vertical resolution.
    if height in QUALITY and height:
        return height
    if width and height and 1.7 <= width / height <= 2.65:
        tier = {
            640: 360,
            848: 480,
            854: 480,
            960: 540,
            1280: 720,
            1920: 1080,
            2560: 1440,
            3840: 2160,
        }.get(width)
        if tier and height <= tier:
            return tier
    if allow_original:
        return 0
    raise ValueError("Sifat aniqlanmadi.")


def parse_video(caption, height, lookup, *, width=None, filename="", by_title=None):
    """Return a known catalog key, None for manual captions, or a useful error."""
    text = "".join(ch for ch in caption if unicodedata.category(ch) != "Cf")
    text = re.split(r"(?i)\btasnif\s*:", text, maxsplit=1)[0]
    # The bot displays its alias as "Kod: 3 · 6012".
    codes = {resolve_code(c) for c in CODE.findall(text) + URL_CODE.findall(text)}
    if by_title and (name := source_title(text)):
        match = by_title(name)
        if match:
            codes.add(match)
        elif not codes:
            return None
    if not codes:
        return None
    if len(codes) != 1 or not valid_code(code := codes.pop()):
        raise ValueError("Izohdagi kino kodi noaniq.")
    quality = video_quality(text, height, width, filename, allow_original=True)
    numbers = {a or b for a, b in PART.findall(text)}
    if (
        len(numbers) > 1
        or any(len(n) > 5 or int(n) < 1 for n in numbers)
        or re.search(r"\d+\s*[-–—]\s*\d+\s*[-–—]?\s*qism", text, re.IGNORECASE)
    ):
        raise ValueError("Izohdagi qism raqami noaniq.")
    film = lookup(code)
    if not film:
        raise ValueError(f"{code} kodi katalogda topilmadi.")
    if not numbers and (
        film["episodes"]
        or film.get("parts")
        or re.search(r"\b(?:serial|qism|fasl)\b", text, re.IGNORECASE)
    ):
        raise ValueError(f"{code} uchun qism raqami kerak.")
    return VideoKey(code, int(numbers.pop()) if numbers else 1, quality)

"""Parse Telegram video captions. Never fetch the file or follow caption links."""

import re
import unicodedata
from dataclasses import dataclass

from catalog import resolve_code, valid_code

QUALITY = (0, 144, 240, 360, 480, 540, 720, 1080, 1440, 2160)

CODE = re.compile(
    r"(?<!\w)(?:kino\s*)?(?:kod(?:i)?|код)\s*[:=#№–—-]?\s*([0-9]+)\b", re.IGNORECASE
)
URL_CODE = re.compile(
    r"https?://(?:www\.)?uzmovi\.net/(?:[\w-]+/)*([0-9]+)-", re.IGNORECASE
)
PIXELS = re.compile(r"(?<!\d)([0-9]{2,5})\s*[pр]\b", re.IGNORECASE)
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


def video_quality(text, height):
    qualities = set(PIXELS.findall(text))
    if len(qualities) > 1:
        raise ValueError("Izohda bir nechta sifat ko‘rsatilgan.")
    quality = int(qualities.pop()) if qualities else height
    if quality not in QUALITY or not quality:
        raise ValueError("Sifat aniqlanmadi.")
    return quality


def parse_video(caption, height, lookup):
    """Return a known catalog key, None for manual captions, or a useful error."""
    text = "".join(ch for ch in caption if unicodedata.category(ch) != "Cf")
    # The bot displays its alias as "Kod: 3 · 6012".
    codes = {resolve_code(c) for c in CODE.findall(text) + URL_CODE.findall(text)}
    if not codes:
        return None
    if len(codes) != 1 or not valid_code(code := codes.pop()):
        raise ValueError("Izohdagi kino kodi noaniq.")
    quality = video_quality(text, height)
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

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
NAME = re.compile(r"(?im)^\W*(?:(?:kino|film|serial)\s+)?nomi\s*[:–—-]\s*([^\n#]+)")
PART = re.compile(
    r"(?<!\w)([0-9]+)\s*[-–—.]?\s*(?:qism|қисм|серия|seriya|bo[‘’'ʻ]?lim)\b"
    r"|\b(?:qism(?:i)?|қисм|серия|seriya|ep(?:isode)?|s\d{1,2}e)\s*[:=#–—-]?\s*([0-9]+)\b",
    re.IGNORECASE,
)
TITLE_LINE = re.compile(
    r"^\W*(?:🎬|(?:(?:kino|film|serial)\s+)?nomi\s*[:–—-])", re.IGNORECASE
)
PART_RANGE = re.compile(
    r"\d+\s*[-–—]\s*\d+\s*[-–—]?\s*(?:qism|қисм|серия|seriya)", re.IGNORECASE
)
DESCRIPTION = re.compile(
    r"(?im)^\W*(?:tasnif|tavsif|izoh|qisqacha|(?:kino|film|serial) haqida|syujet|описание)\s*[:–—-]\s*"
)


@dataclass(frozen=True)
class VideoKey:
    code: str
    episode: int
    quality: int


def caption_title(text):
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
    return name.strip(" -–—")


def source_title(text):
    return normalize(caption_title(text))


def fields(caption, filename=""):
    """Keep synopsis, ad links and release years out of episode/code detection."""
    text = "".join(ch for ch in caption if unicodedata.category(ch) != "Cf")
    header, about = text, ""
    if match := DESCRIPTION.search(text):
        header = text[: match.start()]
        about = text[match.end() :]
        tail = []
        lines = []
        for line in about.splitlines():
            if re.match(
                r"^\W*(?:(?:kino\s*)?kod(?:i)?|код|sifat|qism)\s*[:=#№–—-]",
                line,
                re.IGNORECASE,
            ):
                tail.append(line)
            elif not re.search(
                r"https?://|t\.me/|@\w+|obuna bo|👉", line, re.IGNORECASE
            ):
                lines.append(line.strip())
        header += "\n" + "\n".join(tail)
        about = "\n".join(lines).strip()[:1600]
    file_text = re.sub(r"[_.]+", " ", filename or "")
    codes = CODE.findall(header) + URL_CODE.findall(header) + CODE.findall(file_text)
    # Preserve the admin's "CODE Title | 720p | 4" format when forwarded.
    legacy = re.fullmatch(
        r"\s*([0-9]{1,12})\s+([^|\n]+)\|\s*([0-9]{3,4})[pP]?\s*(?:\|\s*(\d{1,5})(?:-qism)?)?\s*",
        header.partition("\n")[0],
    )
    if legacy:
        codes.append(legacy[1])
        header = (
            legacy[2].strip() + "\n" + legacy[3] + "p\n" + header.partition("\n")[2]
        )
        if legacy[4]:
            header += "\n" + legacy[4] + "-qism"
    codes += re.findall(r"(?m)^\s*#(\d{1,12})\s*$", header)
    if re.fullmatch(r"\s*[0-9]{1,12}\s*", header):
        codes.append(header.strip())
    return header, about, {resolve_code(c) for c in codes}, file_text


def _extract_part(lines):
    numbers = {int(a or b) for line in lines for a, b in PART.findall(line)}
    if (
        len(numbers) > 1
        or any(not 1 <= n <= 99999 for n in numbers)
        or any(PART_RANGE.search(line) for line in lines)
    ):
        raise ValueError("Izohdagi qism raqami noaniq.")
    return next(iter(numbers), None)


def _episode_source(header, file_text=""):
    header_lines = header.splitlines()
    body_lines = [
        line for line in header_lines if not TITLE_LINE.match(line)
    ] + file_text.splitlines()
    # Ignore episode words inside the movie title when body/filename specifies one.
    if any(PART.search(line) or PART_RANGE.search(line) for line in body_lines):
        return _extract_part(body_lines), False
    episode = _extract_part(header_lines)
    return episode, episode is not None


def episode_number(header, file_text=""):
    # Do not parse "Kod: 9247\nQism: 12" as episode 9247.
    return _episode_source(header, file_text)[0]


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
    text, _, codes, file_text = fields(caption, filename)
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
    episode, from_title = _episode_source(text, file_text)
    film = lookup(code)
    if not film:
        raise ValueError(f"{code} kodi katalogda topilmadi.")
    from_own_title = (
        from_title
        and not (film.get("episodes") or film.get("parts"))
        and any(int(a or b) == episode for a, b in PART.findall(film.get("title", "")))
    )
    if from_own_title:
        episode = None
    series_hint_text = (
        "\n".join(line for line in text.splitlines() if not TITLE_LINE.match(line))
        if from_own_title
        else text
    )
    if not episode and (
        film["episodes"]
        or film.get("parts")
        or re.search(r"\b(?:serial|qism|fasl)\b", series_hint_text, re.IGNORECASE)
    ):
        raise ValueError(f"{code} uchun qism raqami kerak.")
    return VideoKey(code, episode or 1, quality)

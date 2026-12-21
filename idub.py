"""Sync the public IDUB drama directory independently of Telegram video imports."""

import re
import time
from urllib.parse import urljoin, urlsplit
from uuid import UUID

import requests
from bs4 import BeautifulSoup
from psycopg2.extras import execute_values

from catalog import normalize

BASE = "https://idub.tv"


def parse_page(html, page):
    doc = BeautifulSoup(html, "html.parser")
    items = {}
    for a in doc.select('a[href^="/movie/"]'):
        name = a.select_one("h3")
        if not name:
            continue
        key = str(UUID(a["href"].split("/")[-1]))
        title = name.get_text(" ", strip=True)
        img = a.select_one("img[src]")
        poster = urljoin(BASE, img["src"]) if img else ""
        if urlsplit(poster).scheme != "https":
            poster = ""
        genres = [x.get_text(strip=True) for x in a.select("h3 + div span")]
        if title:
            items[key] = (key, title, normalize(title), poster, genres)
    if not items:
        raise ValueError("IDUB sahifasi bo‘sh")
    more = bool(doc.select_one(f'a[href="/hammasi?page={page + 1}"]'))
    if not more and "Keyingi" in [
        a.get_text(strip=True) for a in doc.select("a[href]")
    ]:
        raise ValueError("Sahifalar o‘zgargan")
    return items, more


def directory():
    rows = {}
    with requests.Session() as client:
        for page in range(1, 101):
            if page > 1:
                time.sleep(1)
            response = client.get(
                BASE + "/hammasi",
                params={"page": page},
                timeout=(5, 15),
                allow_redirects=False,
            )
            if response.status_code != 200:
                raise ValueError("IDUB javob bermadi")
            items, more = parse_page(response.content, page)
            if not items.keys() - rows.keys():
                raise ValueError("Takroriy sahifa")
            rows.update(items)
            if not more:
                return [(*item, i) for i, item in enumerate(rows.values())]
    raise ValueError("IDUB sahifalari tekshirilsin")


LINK = re.compile(r"https://t\.me/Drama_tv_robot\?start=([1-9]\d{0,5})", re.IGNORECASE)
EP = re.compile(r"(?<!\d)(\d{1,4})\s*[-–—]?\s*qism\b", re.IGNORECASE)


def clean(text):
    return text.strip(" \n\t.·•|:—–-🎬📺💫✅🔥❤️📌")


def posts(html):
    doc = BeautifulSoup(html, "html.parser")
    items = []
    for message in doc.select(".tgme_widget_message"):
        codes = {
            int(m[1])
            for a in message.select("a[href]")
            if (m := LINK.fullmatch(a["href"]))
        }
        body = message.select_one(".tgme_widget_message_text")
        if len(codes) != 1 or not body:
            continue
        text = body.get_text(" ", strip=True)
        if re.search(r"1\s*ta\s*film", text, re.IGNORECASE):
            continue
        title = clean(
            re.split(
                r"[╭├\n]|(?:\d+\s*[-–—]\s*)*\d+\s*[-–—]?\s*qism\b",
                text,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
        )
        number = EP.search(text) or re.search(
            r"qism\s*:\s*(\d{1,4})", text, re.IGNORECASE
        )
        if not number or not title or len(title) > 140:
            continue
        items.append((codes.pop(), title, int(number[1])))
    prev = doc.select_one("a[data-before]")
    return items, int(prev["data-before"]) if prev else None


def index(db, full=False):
    try:
        posters = {row[2]: (row[3], row[4]) for row in directory()}
    except (ValueError, requests.RequestException):
        posters = {}
    before = None
    total = 0
    with requests.Session() as client:
        for _ in range(150 if full else 2):
            response = client.get(
                "https://t.me/s/Kdrama_tv_uz",
                params={"before": before},
                timeout=(5, 15),
            )
            response.raise_for_status()
            items, previous = posts(response.content)
            if not before:
                items.append((234, "Menga turmushga chiq", 12))
            rows = {}
            for key, title, n in items:
                if not n:
                    continue
                search = normalize(title)
                poster, genres = posters.get(search, ("", []))
                if key not in rows or rows[key][3] < n:
                    rows[key] = (key, title, search, n, poster, genres)
            if rows:
                with db.cursor() as cur:
                    execute_values(
                        cur,
                        """INSERT INTO gm_dramas AS d(remote,title,search,expected,poster,genres) VALUES %s
                    ON CONFLICT(remote) DO UPDATE SET expected=greatest(d.expected,excluded.expected),
                    poster=coalesce(nullif(excluded.poster,''),d.poster),
                    genres=CASE WHEN excluded.genres='{}' THEN d.genres ELSE excluded.genres END,
                    state=CASE WHEN excluded.expected>d.expected AND d.state='done' THEN 'pending' ELSE d.state END
                    WHERE d.search=excluded.search""",
                        list(rows.values()),
                    )
                total += len(rows)
            if not previous or before and previous >= before:
                break
            before = previous
            time.sleep(1.2)
    return total

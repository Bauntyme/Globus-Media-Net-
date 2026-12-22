"""Index public UZMOVi title/episode links. No private players or video downloads."""

import argparse
import json
import re
import time
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup
from psycopg2.extras import Json, execute_values

from catalog import Store, normalize

BASE = "https://uzmovi.net"
POSTER_ORIGINS = ("https://images.uzmovi.net/", "https://telegra.ph/file/")
PREFIX = re.compile(
    r"^https://uzmovi\.net/[^/]+/(\d{1,12})-([^/]+?)(?:/episode/(\d+)/(\d+))?\.html$"
)


def fetch(path, session=requests):
    url = urljoin(BASE, path)
    if urlsplit(url).netloc != "uzmovi.net" or not url.startswith(BASE + "/"):
        raise ValueError("Manzil xato")
    r = session.get(url, timeout=(4, 8), allow_redirects=False)
    if r.status_code != 200:
        raise ValueError(r.status_code)
    return r.content


def links(path, session):
    root = ElementTree.fromstring(fetch(path, session))
    return [e.text for e in root.findall(".//{*}loc")]


def sitemap(session):
    films = {}
    urls = links("/sitemap.xml", session)
    for path in sorted(urls, key=lambda p: "episodes" in p):
        if not re.fullmatch(
            r"https://uzmovi\.net/sitemap/(movies|episodes)(-\d+)?\.xml", path
        ):
            continue
        for url in links(path, session):
            m = PREFIX.fullmatch(url)
            if not m:
                continue
            code, slug, _group, ep = m.groups()
            title = re.split(
                r"-(?:uzbek|ozbek|barcha-qismlari|onlayn-korish)(?:-|$)", slug
            )[0]
            row = films.setdefault(
                code,
                {
                    "source": url.split("/episode/")[0].removesuffix(".html") + ".html",
                    "title": title.replace("-", " ").capitalize(),
                    "episodes": {},
                },
            )
            if ep:
                row["episodes"][str(int(ep))] = url
        print(path.rsplit("/", 1)[1], len(films), flush=True)
        time.sleep(0.6)
    if not films:
        raise ValueError("Bo‘sh katalog")
    return films


def refresh_episodes(db):
    """Only append new episode links to known titles, never remove older entries."""
    known = {
        r["code"]: set(r["numbers"])
        for r in db.read("""
        SELECT code,ARRAY(SELECT jsonb_object_keys(episodes)) AS numbers
        FROM gm_films WHERE split_part(source,'/',3)='uzmovi.net'""")
    }
    additions = {}
    with requests.Session() as session:
        for path in links("/sitemap.xml", session):
            if not re.fullmatch(
                r"https://uzmovi\.net/sitemap/episodes(-\d+)?\.xml", path
            ):
                continue
            for url in links(path, session):
                match = PREFIX.fullmatch(url)
                if not match or not match[4] or match[1] not in known:
                    continue
                code, ep = match[1], str(int(match[4]))
                if 1 <= int(ep) <= 99999 and ep not in known[code]:
                    additions.setdefault(code, {})[ep] = url
            time.sleep(0.6)
    if not additions:
        return 0
    with db.cursor() as cur:
        execute_values(
            cur,
            """WITH changed AS (
          UPDATE gm_films f SET episodes=extra.parts::jsonb || f.episodes
          FROM (VALUES %s) AS extra(code,parts,last_ep)
          WHERE f.code=extra.code AND split_part(f.source,'/',3)='uzmovi.net'
          RETURNING f.code,extra.last_ep
        )
        INSERT INTO gm_import_queue AS q(code,series_end)
        SELECT code,last_ep FROM changed
        ON CONFLICT(code) DO UPDATE SET series_end=greatest(q.series_end,excluded.series_end),
            state=CASE WHEN q.state='running' THEN q.state ELSE 'pending' END,
            retry_at=NULL,reason=CASE WHEN q.state='running' THEN q.reason ELSE '' END""",
            [
                (code, Json(parts), max(map(int, parts)))
                for code, parts in sorted(additions.items())
            ],
        )
    for code in additions:
        db.invalidate(code)
    return sum(map(len, additions.values()))


def picture(el):
    if not el:
        return ""
    url = el.get("data-src") or el.get("src", "")
    return url if url.startswith(POSTER_ORIGINS) else ""


def cards(doc, films, holiday=False):
    for a in doc.select(
        "article.movie-card a.short-images-link[href], .premiere-watch[href]"
    ):
        url = urljoin(BASE, a["href"])
        match = PREFIX.fullmatch(url)
        if not match:
            continue
        node = a.find_parent("article")
        name = a.get("title") or node.get("aria-label", "")
        if not name:
            continue
        item = films.setdefault(match[1], {"source": url, "title": name})
        if holiday:
            item["holiday"] = True
        if "premiere-watch" in a.get("class", []):
            item["banner"] = picture(node.select_one(".premiere-image img"))
            badge = node.select(".premiere-badges span")
            item["info"] = {"badges": [b.get_text(strip=True) for b in badge]}
        else:
            item.update(title=name, poster=picture(a.find("img")))


def describe(film):
    doc = BeautifulSoup(fetch(film["source"]), "html.parser")
    script = doc.select_one('script[type="application/ld+json"]')
    if not script or not doc.select_one("h1 strong"):
        raise ValueError("Metadata yo‘q")
    details = json.loads(script.string)
    facts = {
        row.select_one(".finfo-title").get_text(strip=True): row.select_one(
            ".finfo-text"
        ).get_text(" ", strip=True)
        for row in doc.select(".finfo-block")
        if row.select_one(".finfo-title") and row.select_one(".finfo-text")
    }
    actors = [el["title"] for el in doc.select(".movie-person[title]")][:12]
    ratings = [
        el.get_text(" ", strip=True) for el in doc.select(".movie-rating-badge")
    ][:3]
    info = dict(
        film.get("info", {}),
        facts=facts,
        people=actors,
        ratings=ratings,
        age=details.get("contentRating", ""),
        genres=details.get("genre", []),
    )
    if "about" not in info:
        info["about"] = details.get("description", "")[:1200]
    poster = details.get("image", "")
    film.update(title=doc.select_one("h1 strong").get_text(strip=True), info=info)
    if isinstance(poster, str) and poster.startswith(POSTER_ORIGINS):
        film["poster"] = poster


def enrich(db, film):
    if not film or not film["source"] or "facts" in film["info"]:
        return film
    try:
        describe(film)
        with db.cursor() as cur:
            cur.execute(
                """UPDATE gm_films SET info=info||%s,poster=%s,title=%s,search=%s
                     WHERE code=%s""",
                (
                    Json(film["info"]),
                    film["poster"],
                    film["title"],
                    normalize(film["title"]),
                    film["code"],
                ),
            )
    except (ValueError, requests.RequestException, AttributeError):
        pass
    return film


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--all", action="store_true", help="Posterlarni ham yangilash")
    p.add_argument(
        "--missing", action="store_true", help="Faqat yetishmayotgan posterlarni olish"
    )
    args = p.parse_args()
    s = requests.Session()
    db = Store()
    if args.missing:
        batch = {}
        for film in db.read(
            "SELECT code,title,poster,info,source FROM gm_films WHERE poster='' AND source<>'' ORDER BY code::bigint DESC"
        ):
            try:
                describe(film)
                if film["poster"]:
                    batch[film["code"]] = film
            except (requests.RequestException, ValueError, AttributeError) as exc:
                print("Skipped", film["code"], type(exc).__name__)
                if str(exc) in ("403", "429"):
                    break
            time.sleep(0.75)
            if len(batch) >= 30:
                db.sync(batch)
                batch.clear()
        db.sync(batch)
        print(db.counts())
        return
    films = sitemap(s)
    for path in (
        "/",
        "/collections/yangi-yil-haqida-filmlar",
        "/serialar",
        "/lastnews",
    ):
        doc = BeautifulSoup(fetch(path, s), "html.parser")
        cards(doc, films, "yangi-yil" in path)
        time.sleep(0.7)
    pages = max(
        [
            int(m[1])
            for a in doc.select("a[href]")
            if (m := re.search(r"/lastnews/page/(\d+)", a["href"]))
        ]
        or [1]
    )
    for film in films.values():
        if film.get("banner"):
            try:
                describe(film)
            except (ValueError, requests.RequestException, AttributeError):
                pass
            time.sleep(0.6)
    print(
        "Index",
        len(films),
        "episodes",
        sum(len(f.get("episodes", {})) for f in films.values()),
    )
    db.sync(films)
    print(db.counts())
    if args.all:
        batch = {}
        for n in range(2, pages + 1):
            try:
                cards(
                    BeautifulSoup(fetch(f"/lastnews/page/{n}", s), "html.parser"), batch
                )
            except (requests.RequestException, ValueError) as e:
                print("Skipped", n, str(e)[:50])
                time.sleep(10)
                if str(e) in ("403", "429"):
                    break
            if n % 10 == 0:
                db.sync(batch)
                batch.clear()
                print("Posterlar", n, pages, flush=True)
            time.sleep(1.1)
        db.sync(batch)
        print(db.counts())


if __name__ == "__main__":
    main()

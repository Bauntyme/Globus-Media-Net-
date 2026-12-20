"""Refresh public UZMOVi chart and genre membership, ignoring unrelated sidebars."""

import re
import time

import requests
from bs4 import BeautifulSoup
from psycopg2.extras import execute_values

from catalog import Store
from sync_catalog import PREFIX, fetch

GENRES = {"india": "hind-kinolar", "horror": "ujas", "comedy": "comediy"}


def ranking():
    page = BeautifulSoup(fetch("/"), "html.parser")
    codes = [
        el["data-content-id"] for el in page.select("#top10-panel li[data-content-id]")
    ]
    if len(codes) != 10 or len(set(codes)) != 10 or not all(c.isdigit() for c in codes):
        raise ValueError("TOP 10 ma’lumotlari olinmadi")
    return codes


def parse_page(raw, slug):
    page = BeautifulSoup(raw, "html.parser")
    codes = set()
    for a in page.select(
        ".category-container .col-xs-12 > .shortstory-in a.short-images-link[href]"
    ):
        m = PREFIX.fullmatch(a["href"])
        if m:
            codes.add(m[1])
    if not codes:
        raise ValueError("Katalog bo‘sh")
    pages = max(
        [
            int(m[1])
            for el in page.select("a[href]")
            if (m := re.search("/" + slug + r"/page/(\d+)$", el["href"]))
        ]
        or [1]
    )
    return codes, pages


def update_top(db):
    codes = ranking()
    with db.cursor() as cur:
        execute_values(
            cur,
            """INSERT INTO gm_rank(position,code,updated) SELECT pos, f.code,now()
            FROM (VALUES %s) r(pos,key) JOIN gm_films f ON f.code=r.key
            ON CONFLICT (position) DO UPDATE SET code=excluded.code,updated=excluded.updated""",
            list(enumerate(codes, 1)),
        )
        if cur.rowcount != 10:
            raise ValueError("TOP 10 kodi katalogda yo‘q")
    print("TOP 10", codes, flush=True)


def main():
    db = Store()
    update_top(db)
    s = requests.Session()
    sizes = {key: 1 for key in GENRES}
    found = {key: set() for key in GENRES}
    n = 1
    while n <= max(sizes.values()):
        for k, slug in GENRES.items():
            if n > sizes[k]:
                continue
            path = "/" + slug + (f"/page/{n}" if n > 1 else "")
            for attempt in range(3):
                try:
                    values, pages = parse_page(fetch(path, s), slug)
                    break
                except (ValueError, requests.RequestException) as e:
                    if attempt == 2 or str(e) in ("403", "429"):
                        raise
                    time.sleep(3)
            if n == 1:
                sizes[k] = pages
            found[k].update(values)
            time.sleep(0.55)
        if n == 1 or n % 10 == 0 or n in sizes.values():
            with db.cursor() as cur:
                execute_values(
                    cur,
                    """INSERT INTO gm_genres(genre,code)
                SELECT genre, f.code FROM (VALUES %s) v(genre,id) JOIN gm_films f ON f.code=v.id
                ON CONFLICT DO NOTHING""",
                    [(k, v) for k, ids in found.items() for v in ids],
                    page_size=6000,
                )
            print(n, sizes, {k: len(v) for k, v in found.items()}, flush=True)
        n += 1


if __name__ == "__main__":
    main()

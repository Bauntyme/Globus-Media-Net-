"""Bulk attach existing Telegram file_ids from an admin CSV, without downloading videos."""

import argparse
import csv
from pathlib import Path

from psycopg2.extras import execute_values

from bot import QUALITY
from catalog import Store, resolve_code, valid_code


def rows_from(source):
    rows = []
    seen = set()
    for line, row in enumerate(csv.DictReader(source), 2):
        code = resolve_code(row["code"].strip())
        part = row["part"].strip()
        quality = row["quality"].lower().strip().removesuffix("p")
        kind = row["kind"].strip()
        file_id = row["file_id"].strip()
        if (
            not valid_code(code)
            or not valid_code(part)
            or not 1 <= int(part) <= 99999
            or not valid_code(quality)
            or int(quality) not in QUALITY
            or kind != "video"
            or not file_id
            or len(file_id) > 1000
            or not all(ch.isalnum() or ch in "_-=" for ch in file_id)
        ):
            raise ValueError(f"{line}-qatorda xato bor")
        key = (code, int(part), int(quality))
        if key in seen:
            raise ValueError(f"{line}-qatorda takroriy kod, qism va sifat")
        seen.add(key)
        rows.append((*key, kind, file_id))
    if not rows:
        raise ValueError("Bo‘sh fayl")
    return rows


def attach(db, rows, apply=False):
    with db.cursor() as cur:
        codes = {v[0] for v in rows}
        cur.execute("SELECT code FROM gm_films WHERE code=ANY(%s)", (list(codes),))
        missing = codes - {row["code"] for row in cur.fetchall()}
        if missing:
            raise ValueError(
                "Katalogda yo‘q kodlar — " + ", ".join(sorted(missing)[:10])
            )
        if not apply:
            print(f"{len(rows)} qator tekshirildi. Yozish uchun --apply qo‘shing.")
            return
        result = execute_values(
            cur,
            """INSERT INTO gm_videos(code,episode,quality,kind,file_id)
                VALUES %s ON CONFLICT (code,episode,quality) DO UPDATE
                SET kind='video',file_id=excluded.file_id WHERE gm_videos.kind='document' RETURNING code""",
            rows,
            page_size=1000,
            fetch=True,
        )
        print(
            f"{len(result)} ta video qo‘shildi. Oldindan bor — {len(rows) - len(result)}."
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    with args.csv.open(encoding="utf-8-sig", newline="") as source:
        attach(Store(), rows_from(source), args.apply)

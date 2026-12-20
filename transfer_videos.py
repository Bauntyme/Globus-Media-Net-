"""Import permitted Telegram videos and missing qualities from existing film cards."""

import argparse
import os
import re
import time
from collections import Counter
from getpass import getpass
from itertools import batched

from catalog import Store, resolve_code, valid_code
from media_import import CODE, QUALITY, VideoKey, parse_video
from telegram_api import Telegram


def candidates(messages, films, existing, codes, counts):
    seen = set(existing)
    for message in messages:
        if not message.video or message.out or message.noforwards:
            counts["o‘tkazildi"] += 1
            continue
        try:
            key = parse_video(message.raw_text or "", message.file.height, films.get)
        except ValueError:
            counts["noaniq"] += 1
            continue
        if key is None or (codes and key.code not in codes):
            counts["mos emas"] += 1
            continue
        if key in seen:
            counts["takror"] += 1
            continue
        seen.add(key)
        yield message, key


def options(card, code, *, require_photo=True):
    """Only accept plain quality callbacks on the card for this exact film."""
    if (
        card.out
        or card.noforwards
        or (require_photo and not card.photo)
        or set(CODE.findall(card.raw_text or "")) != {code}
    ):
        return {}
    result = {}
    for row in card.buttons or []:
        for button in row:
            match = re.fullmatch(
                r"\s*(?:📥\ufe0f?\s*)?([0-9]{3,4})[pP]\s*", button.text
            )
            if (
                match
                and int(match[1]) in QUALITY
                and button.data
                and not getattr(button.button, "requires_password", False)
            ):
                result.setdefault(int(match[1]), button)
    return result


def wait_for(client, source, after, accepts):
    for delay in (1, 2, 4, 6, 10):
        time.sleep(delay)
        for message in client.iter_messages(source, min_id=after, limit=12):
            if not message.out and not message.noforwards and accepts(message):
                return message
    raise RuntimeError("Kutilgan javob kelmadi. Qayta so‘rov yuborilmadi.")


def requested(client, source, code, films, existing, apply, limit=100):
    if not getattr(source, "bot", False) or (code and code not in films):
        raise ValueError("Katalogdagi kod va manba bot kerak.")
    cards = {}
    have = set(existing)
    for message in client.iter_messages(source, limit=limit):
        if message.out or message.noforwards:
            continue
        if message.photo:
            match = CODE.search(message.raw_text or "")
            if match:
                number = match[1]
                if (
                    number in films
                    and (not code or code == number)
                    and options(message, number)
                ):
                    cards.setdefault(number, message)
        if message.video:
            try:
                key = parse_video(
                    message.raw_text or "", message.file.height, films.get
                )
            except ValueError:
                continue
            if key and (not code or key.code == code) and key not in have:
                have.add(key)
                yield message
    # --all uses only cards already delivered in the selected chat.
    if (
        code
        and code not in cards
        and not (films[code]["episodes"] or films[code]["parts"])
    ):
        if not apply:
            print("Chatda poster yo‘q. Kod faqat --apply bilan so‘raladi.")
            return
        sent = client.send_message(source, code)
        cards[code] = wait_for(client, source, sent.id, lambda msg: options(msg, code))
    for number, card in cards.items():
        if not (films[number]["episodes"] or films[number]["parts"]):
            yield from missing_qualities(
                client, source, card, number, films, have, apply
            )


def missing_qualities(client, source, card, code, films, have, apply):
    for q, button in options(card, code).items():
        expected = VideoKey(code, 1, q)
        if expected in have:
            continue
        if not apply:
            print(f"{code} · {q}p uchun tugma mavjud")
            continue

        def matches(msg, wanted=expected):
            if not msg.video:
                return False
            try:
                return (
                    parse_video(msg.raw_text or "", msg.file.height, films.get)
                    == wanted
                )
            except ValueError:
                return False

        last_id = client.get_messages(source, limit=1)[0].id
        button.click()
        yield wait_for(client, source, last_id, matches)


def forward_batch(client, target, db, batch):
    messages = [msg for msg, _ in batch]
    keys = {key for _, key in batch}
    sent = client.forward_messages(
        target, messages if len(batch) > 1 else messages[0], silent=True
    )
    if (
        not sent
        or isinstance(sent, list)
        and (len(sent) != len(batch) or not all(sent))
    ):
        raise RuntimeError("Telegram hamma xabarni uzatmadi.")
    for delay in (1, 2, 4, 8, 15, 30):
        time.sleep(delay)
        if len(keys) == 1:
            key = next(iter(keys))
            if db.media(key.code, key.episode, key.quality):
                return
        else:
            rows = db.read(
                """SELECT code,episode,quality FROM gm_videos
                   WHERE kind='video' AND code=ANY(%s)""",
                (list({key.code for key in keys}),),
            )
            keys.difference_update(
                VideoKey(r["code"], r["episode"], r["quality"]) for r in rows
            )
            if not keys:
                return
    raise RuntimeError("Bot videolarni tasdiqlamadi. Import to‘xtatildi.")


def transfer(client, source, target, db, args):
    if getattr(source, "noforwards", False) or source.id == target.id:
        raise ValueError("Himoyalangan yoki noto‘g‘ri manba.")
    if not (getattr(source, "bot", False) or getattr(source, "broadcast", False)):
        raise ValueError("Manba sifatida bot yoki arxiv kanalini tanlang.")
    films = {
        f["code"]: f
        for f in db.read(
            """SELECT code, episodes<>'{}' AS episodes,
           EXISTS(SELECT FROM gm_videos WHERE code=f.code AND episode>1) AS parts
           FROM gm_films f"""
        )
    }
    existing = {
        VideoKey(v["code"], v["episode"], v["quality"])
        for v in db.read(
            "SELECT code,episode,quality FROM gm_videos WHERE kind='video'"
        )
    }
    if getattr(args, "request", False):
        messages = requested(
            client,
            source,
            next(iter(args.code), None),
            films,
            existing,
            args.apply,
            args.limit,
        )
    else:
        messages = client.iter_messages(source, limit=args.limit)
    counts = Counter()
    queue = candidates(messages, films, existing, args.code, counts)
    for batch in batched(queue, getattr(args, "batch", 1)):
        for _, key in batch:
            print(f"{key.code} · {key.episode}-qism · {key.quality}p", flush=True)
        if not args.apply:
            counts["tayyor"] += len(batch)
            continue
        forward_batch(client, target, db, batch)
        counts["biriktirildi"] += len(batch)
    print(dict(counts))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="@bot yoki @kanal")
    parser.add_argument(
        "--request",
        action="store_true",
        help="Film posteridagi yetishmayotgan sifatlarni so‘rash",
    )
    parser.add_argument(
        "--batch",
        type=int,
        default=5,
        choices=range(1, 11),
        help="Bitta guruhdagi video soni",
    )
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument(
        "--code", action="append", help="Kino kodi. Bir necha marta berish mumkin."
    )
    choice.add_argument(
        "--all", action="store_true", help="Tanlangan chatdagi barcha mos kodlar"
    )
    parser.add_argument(
        "--limit", type=int, default=100, help="Oxirgi nechta xabarni tekshirish"
    )
    parser.add_argument(
        "--apply", action="store_true", help="Ruxsatli videolarni botga uzatish"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"@[a-zA-Z][a-zA-Z0-9_]{3,31}", args.source):
        parser.error("Manba uchun @username kiriting.")
    if not 1 <= args.limit <= 100000 or not all(valid_code(c) for c in args.code or []):
        parser.error("Kod yoki limit noto‘g‘ri.")
    args.code = {resolve_code(c) for c in args.code or []}
    if args.request and (
        len(args.code) > 1 or args.source.casefold() != "@zakirovs_ai"
    ):
        parser.error(
            "--request uchun --source @Zakirovs_ai va bitta --code yoki --all kerak"
        )
    if not (os.getenv("TG_API_ID") and os.getenv("TG_API_HASH")):
        parser.error(".env ichida TG_API_ID va TG_API_HASH kerak.")
    from telethon.sessions import MemorySession
    from telethon.sync import TelegramClient

    me = Telegram(os.environ["BOT_TOKEN"])("getMe")
    client = TelegramClient(
        MemorySession(),
        int(os.environ["TG_API_ID"]),
        os.environ["TG_API_HASH"],
        receive_updates=False,
    )
    try:
        client.start(code_callback=lambda: getpass("Telegram tasdiqlash kodi: "))
        if client.get_me().id != int(os.environ["ADMIN_ID"]):
            raise ValueError("Faqat bot admini import qila oladi.")
        target = client.get_entity("@" + me["username"])
        if not target.bot or target.id != me["id"]:
            raise ValueError("Bot ID mos kelmadi.")
        source = client.get_entity(args.source)
        print(
            f"{args.source} → @{me['username']} · "
            + ("import" if args.apply else "tekshiruv")
        )
        transfer(client, source, target, Store(), args)
    finally:
        if client.is_connected():
            try:
                if client.is_user_authorized():
                    client.log_out()
            finally:
                client.disconnect()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except Exception as error:  # noqa: BLE001 - never log requests containing keys
        raise SystemExit("Import to‘xtadi: " + type(error).__name__) from None

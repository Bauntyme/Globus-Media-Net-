"""Run one authorized Telegram import at a time. Never download media."""

import os
import re
import time

from telethon import errors
from telethon.sessions import StringSession
from telethon.sync import TelegramClient

from catalog import Store, valid_code
from import_queue import ImportQueue, Paused
from media_import import CODE, PART, VideoKey, parse_video
from telegram_api import Telegram
from transfer_videos import forward_batch, options, wait_for

SOURCE = "@Zakirovs_ai"


def part_buttons(card, code):
    if not card.photo or set(CODE.findall(card.raw_text or "")) != {code}:
        return {}
    parts = {}
    for row in card.buttons or []:
        for button in row:
            match = re.fullmatch(
                r"\s*(?:📺|🎬|📥|▶️)?\s*([0-9]{1,5})\s*(?:[-–]?\s*qism)?\s*",
                button.text,
                re.IGNORECASE,
            )
            if (
                match
                and int(match[1]) > 0
                and button.data
                and not getattr(button.button, "requires_password", False)
            ):
                parts.setdefault(int(match[1]), button)
    return parts


def video_key(msg, film):
    if msg.out or msg.noforwards or not msg.video:
        return None
    try:
        return parse_video(
            msg.raw_text or "",
            msg.file.height,
            lambda c: film if c == film["code"] else None,
        )
    except ValueError:
        return None


class Importer:
    def __init__(self, client, source, target, db, queue):
        self.client, self.source, self.target = client, source, target
        self.db, self.queue = db, queue

    def store(self, video, key, have):
        self.queue.check()
        forward_batch(self.client, self.target, self.db, [(video, key)])
        have.add(key)

    def run_code(self, code):
        self.db.invalidate(code)
        film = self.db.get(code)
        if not film:
            return "review", "Katalogda topilmadi"
        have = {VideoKey(code, ep, q) for ep, q in film["versions"]}
        history = list(self.client.iter_messages(self.source, limit=100))
        card = None
        for msg in history:
            if msg.out or msg.noforwards:
                continue
            key = video_key(msg, film)
            if key and key not in have:
                self.store(msg, key, have)
            if (
                not card
                and msg.photo
                and (options(msg, code) or part_buttons(msg, code))
            ):
                card = msg
        if card is None:
            self.queue.check()
            sent = self.client.send_message(self.source, code)
            card = wait_for(
                self.client,
                self.source,
                sent.id,
                lambda m: (
                    (m.photo and set(CODE.findall(m.raw_text or "")) == {code})
                    or video_key(m, film)
                ),
            )
            if card.video:
                key = video_key(card, film)
                if key not in have:
                    self.store(card, key, have)
                return "review", "Video keldi, sifatlar ro‘yxati olinmadi"

        qualities = options(card, code)
        parts = part_buttons(card, code)
        if parts and qualities:
            return "review", "Qism va sifat birgalikda ko‘rsatilgan. Tekshirish kerak"
        if parts:
            for ep, button in parts.items():
                if any(key.episode == ep for key in have):
                    continue
                self.fetch(button, film, ep, None, have)
            expected = set(map(int, film["episodes"]))
            if expected - {key.episode for key in have}:
                return "review", "Barcha qismlar ko‘rinmadi"
        elif qualities and not film["episodes"]:
            for quality, button in qualities.items():
                if VideoKey(code, 1, quality) not in have:
                    self.fetch(button, film, 1, quality, have)
        else:
            return "review", "Qism yoki sifat tugmalari aniqlanmadi"
        return "done", ""

    def fetch(self, button, film, episode, quality, have):
        self.queue.check()
        latest = self.client.get_messages(self.source, limit=1)[0].id
        button.click()

        def matches(msg):
            if (
                quality is None
                and options(msg, film["code"], require_photo=False)
                and {a or b for a, b in PART.findall(msg.raw_text)} == {str(episode)}
            ):
                return True
            key = video_key(msg, film)
            return (
                key
                and key.episode == episode
                and (quality is None or key.quality == quality)
            )

        video = wait_for(self.client, self.source, latest, matches)
        key = video_key(video, film)
        if key and key not in have:
            self.store(video, key, have)
        if quality is None:
            for q, option in options(video, film["code"], require_photo=False).items():
                if VideoKey(film["code"], episode, q) not in have:
                    self.fetch(option, film, episode, q, have)


def loop(importer):
    queue = importer.queue
    failures = 0
    while True:
        code = queue.claim()
        if not code:
            if (
                os.getenv("IMPORT_EMBEDDED") == "1"
                and not queue.control("status")["enabled"]
            ):
                return
            time.sleep(20)
            continue
        try:
            state, reason = importer.run_code(code)
        except Paused:
            queue.finish(code, "pending")
            continue
        except errors.FloodWaitError as exc:
            queue.finish(code, "pending", "Telegram kutish vaqti", wait=exc.seconds + 3)
            time.sleep(exc.seconds + 3)
            continue
        except (
            errors.ChatForwardsRestrictedError,
            errors.ChatWriteForbiddenError,
            errors.PeerFloodError,
        ):
            queue.finish(code, "review", "Telegram cheklovi", stop=True)
            continue
        except (OSError, RuntimeError, errors.RPCError) as exc:
            failures += 1
            reason = "Javob tasdiqlanmadi · " + type(exc).__name__
            queue.finish(code, "timeout", reason, wait=30, stop=failures >= 3)
            continue
        failures = 0
        queue.finish(code, state, reason, wait=5)
        print(code, state, flush=True)
        time.sleep(5)


def main():
    # An explicit server-side list bounds what an admin may put in the queue.
    scope = os.environ["IMPORT_CODES"].strip()
    codes = set() if scope == "all" else {x.strip() for x in scope.split(",")}
    if not all(valid_code(code) for code in codes):
        raise SystemExit("IMPORT_CODES noto‘g‘ri.")
    session = os.environ["TG_SESSION"].strip()
    if not session:
        raise SystemExit("TG_SESSION kerak.")
    client = TelegramClient(
        StringSession(session),
        int(os.environ["TG_API_ID"]),
        os.environ["TG_API_HASH"],
        receive_updates=False,
        flood_sleep_threshold=0,
    )
    client.connect()
    try:
        if not client.is_user_authorized() or client.get_me().id != int(
            os.environ["ADMIN_ID"]
        ):
            raise SystemExit("Admin sessiyasini tekshiring.")
        me = Telegram(os.environ["BOT_TOKEN"])("getMe")
        source = client.get_entity(SOURCE)
        target = client.get_entity("@" + me["username"])
        if (
            not source.bot
            or not target.bot
            or source.id == target.id
            or target.id != me["id"]
            or getattr(source, "noforwards", False)
        ):
            raise SystemExit("Telegram manbasi yoki botni tekshiring.")
        db = Store()
        queue = ImportQueue(db)
        print("Navbatga qo‘shildi", queue.seed(codes), flush=True)
        loop(Importer(client, source, target, db, queue))
    finally:
        client.disconnect()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - avoid logging session data
        raise SystemExit("Import to‘xtadi · " + type(exc).__name__) from None

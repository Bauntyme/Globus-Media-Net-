"""Run one authorized Telegram import at a time. Never download media."""

import os
import re
import time
from functools import lru_cache
from itertools import batched

from telethon import errors
from telethon.sessions import StringSession
from telethon.sync import TelegramClient

from catalog import Store, valid_code
from import_queue import ImportQueue, Paused
from media_import import PART, SOURCE, VideoKey
from telegram_api import Telegram
from transfer_videos import forward_batch, matches_card, message_key, options, wait_for


def part_buttons(card, code, by_title=None):
    if not matches_card(card, code, by_title):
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


def video_key(msg, film, by_title=None):
    try:
        return message_key(msg, lambda c: film if c == film["code"] else None, by_title)
    except ValueError:
        return None


class Importer:
    def __init__(self, client, source, target, db, queue):
        self.client, self.source, self.target = client, source, target
        self.db, self.queue = db, queue

        self.by_title = lru_cache(maxsize=256)(db.code_for_title)
        self.history = None

    def store(self, videos, film, have):
        new = {}
        for video in videos:
            key = video_key(video, film, self.by_title)
            if key and key not in have:
                new.setdefault(key, video)
        ordered = sorted(
            new.items(), key=lambda item: (item[0].episode, -item[0].quality)
        )
        for batch in batched(ordered, 5):
            self.queue.check()
            forward_batch(
                self.client, self.target, self.db, [(msg, key) for key, msg in batch]
            )
            have.update(key for key, _ in batch)
        return bool(new)

    def direct(self, first, after, film, have):
        # The source may deliver a whole series in one burst. Read only fresh
        # replies, and stop after consecutive quiet polls or a bounded window.
        messages = {first.id: first}
        quiet = 0
        cursor = after
        for _ in range(25):
            time.sleep(0.85)
            before = len(messages)
            for msg in self.client.iter_messages(self.source, min_id=cursor, limit=500):
                cursor = max(cursor, msg.id)
                if video_key(msg, film, self.by_title):
                    messages[msg.id] = msg
            quiet = quiet + 1 if len(messages) == before else 0
            if quiet >= 2:
                break
        self.store(messages.values(), film, have)
        if quiet < 2:
            return "review", "Javoblar hali tugamagan"
        return self.complete(film, have)

    @staticmethod
    def complete(film, have):
        expected = set(map(int, film["episodes"]))
        if expected - {key.episode for key in have}:
            return "review", "Barcha qismlar ko‘rinmadi"
        if not have:
            return "review", "Video kelmadi"
        return "done", ""

    def run_code(self, code):
        self.db.invalidate(code)
        film = self.db.get(code)
        if not film:
            return "review", "Katalogda topilmadi"
        have = {VideoKey(code, ep, q) for ep, q in film["versions"]}
        # Snapshot once per session. Never rescan 100 messages for every film.
        if self.history is None:
            self.history = list(self.client.iter_messages(self.source, limit=100))
        self.store(self.history, film, have)

        def is_card(msg):
            return bool(
                options(msg, code, by_title=self.by_title)
                or part_buttons(msg, code, self.by_title)
            )

        card = next((msg for msg in self.history if is_card(msg)), None)
        if card is None:
            self.queue.check()
            sent = self.client.send_message(self.source, code)
            card = wait_for(
                self.client,
                self.source,
                sent.id,
                lambda m: is_card(m) or video_key(m, film, self.by_title),
            )
            if card.video and not is_card(card):
                return self.direct(card, sent.id, film, have)
            if card.video:
                self.store([card], film, have)
        qualities = options(card, code, by_title=self.by_title)
        parts = part_buttons(card, code, self.by_title)
        if parts and qualities:
            return "review", "Qism va sifat birgalikda ko‘rsatilgan. Tekshirish kerak"
        if parts:
            for ep, button in parts.items():
                self.fetch(button, film, ep, None, have)
        elif qualities and not film["episodes"]:
            for quality, button in qualities.items():
                if VideoKey(code, 1, quality) not in have:
                    self.fetch(button, film, 1, quality, have)
        else:
            return "review", "Qism yoki sifat tugmalari aniqlanmadi"
        return self.complete(film, have)

    def fetch(self, button, film, episode, quality, have):
        self.queue.check()
        latest = self.client.get_messages(self.source, limit=1)[0].id
        button.click()

        def matches(msg):
            if (
                quality is None
                and options(msg, film["code"], by_title=self.by_title)
                and {a or b for a, b in PART.findall(msg.raw_text)} == {str(episode)}
            ):
                return True
            key = video_key(msg, film, self.by_title)
            return (
                key
                and key.episode == episode
                and (quality is None or key.quality == quality)
            )

        video = wait_for(self.client, self.source, latest, matches)
        key = video_key(video, film, self.by_title)
        if key and key not in have:
            self.store([video], film, have)
        if quality is None:
            for q, option in options(
                video, film["code"], by_title=self.by_title
            ).items():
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

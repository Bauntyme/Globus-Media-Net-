"""Import distinct codes using paired accounts and one shared source limit."""

import asyncio
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from itertools import batched

from telethon import errors
from telethon.sessions import StringSession
from telethon.sync import TelegramClient

from access import credentials, secondary
from catalog import Store, valid_code
from import_notice import import_state
from import_queue import ImportQueue, Paused
from media_import import PART, SOURCE, VideoKey
from source_limits import SourceCooldown, check_replies, click_checked
from telegram_api import Telegram
from transfer_videos import forward_batch, matches_card, message_key, options, wait_for


def part_buttons(card, code, by_title=None):
    if not matches_card(card, code, by_title):
        return {}
    parts = {}
    for row in card.buttons or []:
        for button in row:
            if not button.data or getattr(button.button, "requires_password", False):
                continue
            label = re.sub(r"[\ufe0f\u20e3]", "", button.text).strip(
                " 📺🎬📥▶🔹🔸✅🔢⬇"
            )
            match = PART.fullmatch(label)
            number = (match[1] or match[2]) if match else label
            if re.fullmatch(r"[0-9]{1,5}", number) and int(number):
                parts.setdefault(int(number), button)
    return parts


def next_page(card):
    for row in card.buttons or []:
        for button in row:
            if (
                button.data
                and not getattr(button.button, "requires_password", False)
                and re.fullmatch(
                    r"\s*(?:➡️?|→|»|⏭️?)?\s*(?:keyingi(?: sahifa| qismlar)?|next|далее|следующая)?\s*(?:➡️?|→|»|⏭️?)?\s*",
                    button.text,
                    re.IGNORECASE,
                )
                and button.text.strip()
            ):
                return button
    return None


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
        self.existing_parts = set()

    def store(self, videos, film, have):
        new = {}
        for video in videos:
            key = video_key(video, film, self.by_title)
            if key and key.episode not in self.existing_parts and key not in have:
                new.setdefault(key, video)
        ordered = sorted(
            new.items(), key=lambda item: (item[0].episode, -item[0].quality)
        )
        for batch in batched(ordered, 5):
            self.queue.check(film["code"])
            forward_batch(
                self.client, self.target, self.db, [(msg, key) for key, msg in batch]
            )
            have.update(key for key, _ in batch)
        return bool(new)

    def direct(self, first, after, film, have, *, check_complete=True):
        # The source may deliver a whole series in one burst. Read only fresh
        # replies, and stop after consecutive quiet polls or a bounded window.
        messages = {first.id: first}
        quiet = 0
        cursor = after
        for _ in range(25):
            time.sleep(0.85)
            before = len(messages)
            replies = list(
                self.client.iter_messages(self.source, min_id=cursor, limit=500)
            )
            check_replies(replies)
            for msg in replies:
                cursor = max(cursor, msg.id)
                if video_key(msg, film, self.by_title):
                    messages[msg.id] = msg
            quiet = quiet + 1 if len(messages) == before else 0
            if quiet >= 2:
                break
        self.store(messages.values(), film, have)
        if quiet < 2:
            return "review", "Javoblar hali tugamagan"
        return self.complete(film, have) if check_complete else None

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
        if not film or film["code"] != code:
            return "review", "Katalog kodi mos kelmadi"
        have = {VideoKey(code, ep, q) for ep, q in film["versions"]}
        self.existing_parts = {key.episode for key in have}
        if self.complete(film, have)[0] == "done":
            return "done", ""
        # Snapshot once per session. Never rescan 100 messages for every film.
        if self.history is None:
            self.history = list(self.client.iter_messages(self.source, limit=100))
        check_replies(self.history)
        self.store(self.history, film, have)

        def is_card(msg):
            return bool(
                options(msg, code, by_title=self.by_title)
                or part_buttons(msg, code, self.by_title)
            )

        # Prefer the first page over an episode's nested quality menu.
        cards = [msg for msg in self.history if is_card(msg)]
        menus = [m for m in cards if part_buttons(m, code, self.by_title)]
        card = min(
            menus, key=lambda m: min(part_buttons(m, code, self.by_title)), default=None
        )
        if not card:
            card = next((m for m in cards if not PART.search(m.raw_text)), None)
        if card is None:
            if self.complete(film, have)[0] == "done":
                return "done", ""
            self.queue.check(code)
            self.queue.pace()
            latest = self.client.get_messages(self.source, limit=1)
            if isinstance(latest, list) and latest and hasattr(latest[0], "out"):
                check_replies(latest)
            # Another upload may have filled the gap during pacing.
            self.db.invalidate(code)
            film = self.db.get(code)
            if not film or film["code"] != code:
                return "review", "Katalog kodi mos kelmadi"
            have = {VideoKey(code, ep, q) for ep, q in film["versions"]}
            self.existing_parts = {key.episode for key in have}
            if self.complete(film, have)[0] == "done":
                return "done", ""
            self.queue.check(code)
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
        if parts:
            return self.series(card, film, have)
        if qualities:
            for quality, button in qualities.items():
                expected = set(map(int, film["episodes"])) - self.existing_parts
                available = {k.episode for k in have if k.quality == quality}
                if expected and expected <= available:
                    continue
                if not expected and not film.get("parts") and 1 in available:
                    continue
                issue = self.fetch_quality(card, button, film, quality, have)
                if issue:
                    return issue
        else:
            return "review", "Qism yoki sifat tugmalari aniqlanmadi"
        return self.complete(film, have)

    def press(self, code, card, button, matches):
        self.queue.check(code)
        self.queue.pace()
        latest = self.client.get_messages(self.source, limit=1)[0]
        if hasattr(latest, "out"):
            check_replies([latest])
        self.queue.check(code)
        click_checked(button)
        return wait_for(self.client, self.source, latest.id, matches, edited=card)

    def fetch_quality(self, card, button, film, quality, have):
        # Some series expose the quality first, then the episode keyboard.
        code = film["code"]

        def matches(msg):
            if part_buttons(msg, code, self.by_title):
                return True
            key = video_key(msg, film, self.by_title)
            return key and key.quality == quality

        response = self.press(code, card, button, matches)
        if part_buttons(response, code, self.by_title):
            return self.series(response, film, have, quality)
        elif film["episodes"] or film.get("parts"):
            return self.direct(
                response, response.id - 1, film, have, check_complete=False
            )
        else:
            self.store([response], film, have)

    def series(self, card, film, have, quality=None):
        code = film["code"]
        completed = self.queue.completed(code) if have and quality is None else set()
        seen = set()
        while True:
            parts = part_buttons(card, code, self.by_title)
            if not parts.keys() - seen:
                return "review", "Qismlar sahifasi takrorlandi"
            for ep in sorted(parts.keys() - seen):
                seen.add(ep)
                if ep in self.existing_parts:
                    continue
                if quality is not None and VideoKey(code, ep, quality) in have:
                    continue
                if ep in completed and any(key.episode == ep for key in have):
                    continue
                self.fetch(card, parts[ep], film, ep, quality, have)
                if not any(key.episode == ep for key in have):
                    return "review", f"{ep}-qism tasdiqlanmadi"
                if quality is None:
                    self.queue.mark_part(code, ep)
            button = next_page(card)
            if not button:
                return self.complete(film, have) if quality is None else None
            card = self.press(
                code,
                card,
                button,
                lambda msg: bool(part_buttons(msg, code, self.by_title)),
            )

    def fetch(self, card, button, film, episode, quality, have):
        def matches(msg):
            if (
                quality is None
                and options(msg, film["code"], by_title=self.by_title)
                and {int(a or b) for a, b in PART.findall(msg.raw_text)} == {episode}
            ):
                return True
            key = video_key(msg, film, self.by_title)
            return (
                key
                and key.episode == episode
                and (quality is None or key.quality == quality)
            )

        video = self.press(film["code"], card, button, matches)
        key = video_key(video, film, self.by_title)
        if key and key.episode == episode and key not in have:
            self.store([video], film, have)
        if quality is None:
            for q, option in options(
                video, film["code"], by_title=self.by_title
            ).items():
                if VideoKey(film["code"], episode, q) not in have:
                    self.fetch(video, option, film, episode, q, have)


def loop(importer, stopping=None):
    queue = importer.queue
    failures = 0
    while not stopping or not stopping.is_set():
        code = queue.claim()
        if not code:
            if queue.idle:
                if stopping:
                    stopping.wait(queue.idle)
                else:
                    time.sleep(queue.idle)
                continue
            status = queue.control("status")
            if not status["enabled"] or status["delay"]:
                return
            time.sleep(3)
            continue
        try:
            state, reason = importer.run_code(code)
        except Paused:
            queue.finish(code, "pending")
            continue
        except SourceCooldown as exc:
            queue.cooldown(exc.seconds)
            queue.finish(code, "pending", "Manba cheklovi")
            importer.history = None
            failures = 0
            continue
        except errors.FloodWaitError as exc:
            queue.finish(
                code,
                "pending",
                "Telegram kutish vaqti",
                wait=exc.seconds + 3,
                notice="telegram",
            )
            importer.history = None
            continue
        except (
            errors.ChatForwardsRestrictedError,
            errors.ChatWriteForbiddenError,
            errors.PeerFloodError,
        ):
            queue.finish(
                code, "review", "Telegram cheklovi", stop=True, notice="blocked"
            )
            continue
        except (OSError, RuntimeError, errors.RPCError) as exc:
            failures += 1
            reason = "Javob tasdiqlanmadi · " + type(exc).__name__
            if failures >= 3:
                reason = "Manbadan uch marta javob kelmadi · bir soat tanaffus"
                importer.history = None
            queue.finish(code, "timeout", reason, wait=3600 if failures >= 3 else 30)
            continue
        failures = 0
        recorded = queue.finish(code, state, reason)
        if recorded:
            print(code, recorded, flush=True)


def run_account(queue, account, login, me, stopping):
    # Telethon sync clients must each own their thread's event loop.
    event_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(event_loop)
    client = None
    try:
        api_id, api_hash, session = login
        client = TelegramClient(
            StringSession(session),
            api_id,
            api_hash,
            receive_updates=False,
            flood_sleep_threshold=0,
        )
        client.connect()
        if not client.is_user_authorized() or client.get_me().id != account.admin:
            raise RuntimeError("Import sessiyasini tekshiring.")
        source = client.get_entity(SOURCE)
        target = client.get_entity("@" + me["username"])
        if (
            not source.bot
            or not target.bot
            or source.id == target.id
            or target.id != me["id"]
            or getattr(source, "noforwards", False)
        ):
            raise RuntimeError("Telegram manbasi yoki botni tekshiring.")
        loop(Importer(client, source, target, queue.db, queue), stopping)
    finally:
        try:
            if client and client.is_connected():
                client.disconnect()
        finally:
            event_loop.close()
            asyncio.set_event_loop(None)


def run_accounts(queue, api):
    db = queue.db
    accounts = [(queue, db.staff, credentials(db, db.staff))]
    other = secondary(db, db.staff)
    if other:
        accounts.append((queue.peer(), other, credentials(db, other, second=True)))
    me = api("getMe")
    stopping = threading.Event()
    with ThreadPoolExecutor(max_workers=len(accounts)) as pool:
        jobs = [
            pool.submit(run_account, *account, me, stopping) for account in accounts
        ]
        try:
            for job in as_completed(jobs):
                job.result()
        finally:
            stopping.set()


def main():
    scope = os.environ["IMPORT_CODES"].strip()
    codes = set() if scope == "all" else {x.strip() for x in scope.split(",")}
    if not all(valid_code(code) for code in codes):
        raise SystemExit("IMPORT_CODES noto‘g‘ri.")
    db = Store()
    api = Telegram(os.environ["BOT_TOKEN"])
    embedded = os.getenv("IMPORT_EMBEDDED") == "1"
    while True:
        if not embedded:
            state = import_state(db, api)
            if not state["enabled"] or state["delay"] or state.get("tick"):
                time.sleep(state.get("tick") or state["delay"] or 20)
                continue
        queue = ImportQueue(db)
        if not queue.reserve():
            time.sleep(5)
        else:
            try:
                print("Navbatga qo‘shildi", queue.seed(codes), flush=True)
                run_accounts(queue, api)
            finally:
                queue.release()
        if embedded:
            return


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - avoid logging session data
        raise SystemExit("Import to‘xtadi · " + type(exc).__name__) from None

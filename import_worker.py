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
from transfer_videos import (
    FilePreparing,
    NoSourceReply,
    UnmatchedReply,
    forward_batch,
    matches_card,
    message_key,
    options,
    wait_for,
)


def range_buttons(card):
    """Read inclusive episode tabs, excluding the active bullet-marked tab."""
    tabs = {}
    for row in card.buttons or []:
        for button in row:
            match = re.fullmatch(
                r"\s*([•●·]?)\s*([0-9]{1,5})\s*[-–—−]\s*([0-9]{1,5})\s*", button.text
            )
            if not match:
                continue
            lo, hi = int(match[2]), int(match[3])
            if 1 <= lo <= hi:
                selectable = (
                    not match[1]
                    and button.data
                    and not getattr(button.button, "requires_password", False)
                )
                tabs[lo, hi] = button if selectable else None
    return tabs


def part_buttons(card, code, by_title=None, *, linked_id=None):
    # A generic prompt must be an edit of the same message or a direct reply.
    if not matches_card(card, code, by_title) and (
        not linked_id
        or linked_id
        not in (getattr(card, "id", None), getattr(card, "reply_to_msg_id", None))
        or card.out
        or card.noforwards
        or not re.fullmatch(
            r"\s*📺?\s*Qismni tanlang\s*👇?\s*(?:\(🔴\s*[-–—]\s*ko['‘’ʻ]?rilganlar\))?\s*",
            card.raw_text or "",
            re.IGNORECASE,
        )
    ):
        return {}
    parts = {}
    for row in card.buttons or []:
        for button in row:
            if not button.data or getattr(button.button, "requires_password", False):
                continue
            label = re.sub(r"[\ufe0f\u20e3]", "", button.text).strip(
                " 📺🎬📥▶🔴🔹🔸✅🔢⬇"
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
                    r"\s*(?:➡️?|→|»|⏭️?|▶️?|›|>)?\s*(?:keyingi(?: sahifa| qismlar)?|next|далее|впер[её]д|следующая(?: страница)?)?\s*(?:➡️?|→|»|⏭️?|▶️?|›|>)?\s*",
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
        self.last = 0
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
        for _ in range(500):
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
            if len(messages) >= 10:
                self.store(messages.values(), film, have)
                messages.clear()
            if quiet >= 2:
                break
        self.store(messages.values(), film, have)
        if quiet < 2:
            return "review", "Javoblar hali tugamagan"
        return self.complete(film, have) if check_complete else None

    def complete(self, film, have):
        last = max(self.last, max((key.episode for key in have), default=0))
        expected = set(range(1, last + 1))
        missing = expected - {key.episode for key in have}
        if missing:
            return (
                "review",
                f"{len(missing)} ta qism yetishmaydi · birinchisi {min(missing)}-qism",
            )
        if not have:
            return "review", "Video kelmadi"
        return "done", ""

    def run_code(self, code, *, fresh=False):
        self.db.invalidate(code)
        film = self.db.get(code)
        if not film or film["code"] != code:
            return "review", "Katalog kodi mos kelmadi"
        end = self.queue.series_end(code)
        self.last = max(
            end if isinstance(end, int) else 0,
            max(map(int, film["episodes"]), default=0),
        )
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
        cards = [] if fresh else [msg for msg in self.history if is_card(msg)]
        menus = [m for m in cards if part_buttons(m, code, self.by_title)]
        card = min(
            menus, key=lambda m: min(part_buttons(m, code, self.by_title)), default=None
        )
        if card:
            first_missing = next(
                (i for i in range(1, self.last + 1) if i not in self.existing_parts), 1
            )
            if min(part_buttons(card, code, self.by_title)) > first_missing and not any(
                lo <= first_missing <= hi and btn
                for (lo, hi), btn in range_buttons(card).items()
            ):
                card = None
        else:
            card = next((m for m in cards if not PART.search(m.raw_text)), None)
        request_id = None
        if card is None:
            if self.complete(film, have)[0] == "done":
                return "done", ""
            self.queue.check(code)
            self.queue.pace()
            latest = self.client.get_messages(self.source, limit=24)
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
            request_id = sent.id
            card = wait_for(
                self.client,
                self.source,
                sent.id,
                lambda m: (
                    is_card(m)
                    or part_buttons(m, code, self.by_title, linked_id=request_id)
                    or video_key(m, film, self.by_title)
                ),
            )
            if card.video and not is_card(card):
                return self.direct(card, sent.id, film, have)
            if card.video:
                self.store([card], film, have)
        qualities = options(card, code, by_title=self.by_title)
        parts = part_buttons(card, code, self.by_title, linked_id=request_id)
        if parts:
            return self.series(card, film, have, linked_id=request_id)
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
        self.queue.pace(button=True)
        latest = self.client.get_messages(self.source, limit=24)
        check_replies(latest)
        # The source can edit the keyboard immediately after delivering a video.
        # Reuse the history read above to pick up rotated callback data.
        menu_id = getattr(card, "id", None)
        current = next((m for m in latest if menu_id and m.id == menu_id), None)
        if current and getattr(current, "buttons", None):
            old = part_buttons(card, code, self.by_title, linked_id=menu_id)
            episode = next((n for n, b in old.items() if b is button), None)
            if episode:
                updated = part_buttons(current, code, self.by_title, linked_id=menu_id)
                if episode not in updated:
                    raise errors.DataInvalidError(request=None)
                card, button = current, updated[episode]
        latest = latest[0]
        self.queue.check(code)
        click_checked(button)
        return wait_for(self.client, self.source, latest.id, matches, edited=card)

    def fetch_quality(self, card, button, film, quality, have):
        # Some series expose the quality first, then the episode keyboard.
        code = film["code"]

        linked_id = getattr(card, "id", None)

        def matches(msg):
            if part_buttons(msg, code, self.by_title, linked_id=linked_id):
                return True
            key = video_key(msg, film, self.by_title)
            return key and key.quality == quality

        response = self.press(code, card, button, matches)
        if part_buttons(response, code, self.by_title, linked_id=linked_id):
            return self.series(response, film, have, quality, linked_id=linked_id)
        elif film["episodes"] or film.get("parts"):
            return self.direct(
                response, response.id - 1, film, have, check_complete=False
            )
        else:
            self.store([response], film, have)

    def refresh_episode(self, card, code, episode):
        """Resolve a stale callback against the same Telegram menu, including page resets."""
        menu_id = getattr(card, "id", None)
        if not menu_id:
            return None
        self.queue.check(code)
        current = self.client.get_messages(self.source, ids=menu_id)
        if not current or current.id != menu_id:
            return None
        check_replies([current])

        def entries(msg):
            return part_buttons(msg, code, self.by_title, linked_id=menu_id)

        buttons = entries(current)
        if not buttons:
            return None
        if episode not in buttons:
            tab = next(
                (
                    b
                    for (lo, hi), b in range_buttons(current).items()
                    if lo <= episode <= hi and b
                ),
                None,
            )
            if not tab:
                return None
            current = self.press(
                code, current, tab, lambda msg: episode in entries(msg)
            )
            buttons = entries(current)
        return current, buttons

    def series(self, card, film, have, quality=None, *, linked_id=None):
        code = film["code"]
        completed = self.queue.completed(code) if have and quality is None else set()
        seen = set()
        visited = set()
        mismatches = 0
        while True:
            parts = part_buttons(card, code, self.by_title, linked_id=linked_id)
            if not parts.keys() - seen:
                return "review", "Qismlar sahifasi takrorlandi"
            tabs = range_buttons(card)
            button = next_page(card)
            self.last = max(
                self.last,
                max(parts) + int(bool(button) and not tabs),
                max((hi for _, hi in tabs), default=0),
            )
            self.queue.remember_page(code, self.last)
            for ep in sorted(parts.keys() - seen):
                seen.add(ep)
                if ep in self.existing_parts or (
                    quality is None and any(k.episode == ep for k in have)
                ):
                    continue
                if quality is not None and VideoKey(code, ep, quality) in have:
                    continue
                if ep in completed and any(key.episode == ep for key in have):
                    continue
                try:
                    try:
                        self.fetch(card, parts[ep], film, ep, quality, have)
                    except errors.DataInvalidError:
                        refreshed = self.refresh_episode(card, code, ep)
                        if not refreshed:
                            raise
                        card, updated = refreshed
                        parts.update(updated)
                        self.fetch(card, updated[ep], film, ep, quality, have)
                except FilePreparing:
                    # A known unavailable episode should not block later ones.
                    continue
                except UnmatchedReply:
                    mismatches += 1
                    if mismatches >= 3:
                        raise
                    continue
                mismatches = 0
                if not any(key.episode == ep for key in have):
                    continue
                if quality is None:
                    self.queue.mark_part(code, ep)
            # A refresh can change all callback data, including the next tab.
            tabs = range_buttons(card)
            button = next_page(card)
            # Jump directly over tabs whose episodes already exist in Neon.
            covered = (
                self.existing_parts
                | seen
                | {k.episode for k in have if quality is None or k.quality == quality}
            )
            target = None
            for (lo, hi), tab in sorted(tabs.items()):
                if (
                    tab
                    and (lo, hi) not in visited
                    and any(n not in covered for n in range(lo, hi + 1))
                ):
                    target = (lo, hi)
                    visited.add(target)
                    button = tab
                    break
            if not button or (
                tabs
                and not target
                and all(n in covered for n in range(1, self.last + 1))
            ):
                return self.complete(film, have) if quality is None else None
            linked_id = getattr(card, "id", None)

            def changed_page(msg, target=target, linked_id=linked_id):
                numbers = part_buttons(
                    msg, code, self.by_title, linked_id=linked_id
                ).keys()
                return bool(numbers - seen) and (
                    not target
                    or min(numbers) >= target[0]
                    and max(numbers) <= target[1]
                )

            card = self.press(code, card, button, changed_page)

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


WATCH = ("source", "silent", "estimate")


def record_limit(queue, exc):
    if exc.estimated:
        queue.cooldown(exc.seconds, estimated=True)
    else:
        queue.cooldown(exc.seconds)


def observe(importer):
    # Read only. Callback alerts cannot be reopened from chat history.
    try:
        importer.history = list(
            importer.client.iter_messages(importer.source, limit=100)
        )
        check_replies(importer.history)
    except SourceCooldown as exc:
        record_limit(importer.queue, exc)
    except errors.FloodWaitError as exc:
        importer.queue.cooldown(exc.seconds + 3, telegram=True)


def monitor(importer, stopping, api, status):
    while status and status["notice_kind"] in WATCH and not stopping.is_set():
        try:
            observe(importer)
        except (OSError, errors.RPCError):
            pass
        state = import_state(importer.db, api)
        if (
            not state["enabled"]
            or not state["delay"]
            or state["notice_kind"] not in WATCH
        ):
            return
        if stopping.wait(min(state["delay"], 60)):
            return
        status = importer.queue.watch_state()


def loop(importer, stopping=None, api=None):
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
            status = queue.watch_state()
            if status and stopping and api:
                monitor(importer, stopping, api, status)
            return
        try:
            try:
                state, reason = importer.run_code(code)
            except errors.DataInvalidError:
                # One fresh menu request; never replay an invalid cached callback.
                importer.history = None
                state, reason = importer.run_code(code, fresh=True)
        except Paused:
            queue.finish(code, "pending")
            continue
        except SourceCooldown as exc:
            record_limit(queue, exc)
            queue.finish(code, "pending", "Manba cheklovi")
            importer.history = None
            failures = 0
            continue
        except errors.DataInvalidError:
            importer.history = None
            queue.finish(code, "review", "Qism menyusi eskirdi · qayta tekshiriladi")
            continue
        except FilePreparing:
            queue.finish(code, "review", "Fayl tayyorlanmoqda")
            importer.history = None
            continue
        except NoSourceReply:
            queue.cooldown(55 * 60, silent=True)
            queue.finish(code, "pending", "Manba javob bermadi")
            importer.history = None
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
            queue.finish(code, "timeout", reason, wait=3600 if failures >= 3 else 0)
            continue
        failures = 0
        recorded = queue.finish(code, state, reason)
        if recorded == "review":
            importer.history = None
        if recorded:
            print(code, recorded, flush=True)


def run_account(queue, account, login, me, stopping, api=None, ready=None):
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
        importer = Importer(client, source, target, queue.db, queue)
        observe(importer)
        if ready:
            ready.wait(timeout=60)
        loop(importer, stopping, api)
    except Exception:
        if ready:
            ready.abort()
        raise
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
    ready = threading.Barrier(len(accounts))
    with ThreadPoolExecutor(max_workers=len(accounts)) as pool:
        jobs = [
            pool.submit(run_account, *account, me, stopping, api, ready)
            for account in accounts
        ]
        try:
            for job in as_completed(jobs):
                job.result()
        finally:
            stopping.set()


def snapshot_once(db):
    from psycopg2.extras import Json

    with db.cursor() as cur:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS gm_source_snapshot(account bigint PRIMARY KEY, data jsonb NOT NULL, created timestamptz NOT NULL DEFAULT now())"
        )
    if db.read("SELECT 1 FROM gm_source_snapshot LIMIT 1"):
        return
    targets = [(db.staff, False)]
    sec = secondary(db, db.staff)
    if sec:
        targets.append((sec, True))
    for account, is_sec in targets:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        client = None
        items = []
        err = None
        try:
            api_id, api_hash, session = credentials(db, account, second=is_sec)
            client = TelegramClient(
                StringSession(session),
                api_id,
                api_hash,
                receive_updates=False,
                flood_sleep_threshold=0,
            )
            client.connect()
            src = client.get_entity(SOURCE)
            for m in client.iter_messages(src, limit=120):
                btns = [
                    [
                        {
                            "text": b.text,
                            "data": bool(b.data),
                        }
                        for b in row
                    ]
                    for row in (m.buttons or [])
                ]
                f = getattr(m, "file", None)
                items.append(
                    {
                        "id": m.id,
                        "out": bool(m.out),
                        "reply_to": getattr(m, "reply_to_msg_id", None),
                        "photo": bool(m.photo),
                        "video": bool(m.video),
                        "doc": bool(m.document),
                        "noforwards": bool(m.noforwards),
                        "text": (m.raw_text or "")[:300],
                        "buttons": btns,
                        "file_name": getattr(f, "name", None) if f else None,
                    }
                )
        except Exception as exc:  # noqa: BLE001 - diagnostic snapshot
            err = f"{type(exc).__name__}: {exc}"
        finally:
            if client and client.is_connected():
                client.disconnect()
            loop.close()
            asyncio.set_event_loop(None)
        with db.cursor() as cur:
            cur.execute(
                "INSERT INTO gm_source_snapshot(account, data) VALUES (%s, %s) ON CONFLICT (account) DO NOTHING",
                (account.admin, Json({"error": err, "msgs": items})),
            )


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
            if not state["enabled"] or (
                (state["delay"] or state.get("tick"))
                and state["notice_kind"] not in WATCH
            ):
                time.sleep(state.get("tick") or state["delay"] or 20)
                continue
        queue = ImportQueue(db)
        if not queue.reserve(watch=True):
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

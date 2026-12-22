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
from media_import import PART, SOURCE, VideoKey, episode_number, fields
from source_limits import SourceCooldown, check_replies, click_checked
from telegram_api import Telegram
from transfer_videos import (
    FilePreparing,
    NoSourceReply,
    SourceDeleted,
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


def _has_episode(have, code, ep, quality):
    if quality is None:
        return any(k.episode == ep for k in have)
    return VideoKey(code, ep, quality) in have


def is_pending_button(button):
    return any(mark in (getattr(button, "text", "") or "") for mark in ("⏳", "⌛"))


def caption_episode(msg):
    text = getattr(msg, "raw_text", "") or ""
    if not text:
        return None
    header, _, _, file_text = fields(
        text, getattr(getattr(msg, "file", None), "name", None) or ""
    )
    try:
        return episode_number(header, file_text)
    except ValueError:
        return None


def part_buttons(card, code, by_title=None, *, linked_id=None):
    # A generic prompt must be an edit of the same message or a direct reply.
    if not matches_card(card, code, by_title) and (
        not linked_id
        or linked_id
        not in (getattr(card, "id", None), getattr(card, "reply_to_msg_id", None))
        or card.out
        or card.noforwards
        or not re.fullmatch(
            r"\s*📺?\s*(?:Qismni tanlang|Выберите серию)\s*👇?\s*(?:\(🔴\s*[-–—]\s*(?:ko['‘’ʻ]?rilganlar|просмотренные)\))?\s*",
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
                " 📺🎬📥▶🔴🔹🔸✅🔢⬇⏳⌛"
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
        self.seen_videos = {}

    def _record_videos(self, messages):
        for msg in messages:
            msg_id = getattr(msg, "id", None)
            if (
                msg_id is not None
                and getattr(msg, "video", False)
                and not getattr(msg, "out", False)
                and not getattr(msg, "noforwards", False)
            ):
                self.seen_videos[msg_id] = msg

    def _harvest(self, film, have, *initial):
        batch = []
        seen_ids = set()
        for msg in initial:
            if not getattr(msg, "video", False):
                continue
            msg_id = getattr(msg, "id", None)
            if msg_id is not None:
                seen_ids.add(msg_id)
                self.seen_videos.pop(msg_id, None)
            batch.append(msg)
        for msg_id in list(self.seen_videos):
            msg = self.seen_videos.pop(msg_id)
            if msg_id not in seen_ids:
                batch.append(msg)
        if not batch:
            return set()
        before = {k.episode for k in have}
        self.store(batch, film, have)
        return {k.episode for k in have} - before

    def store(self, videos, film, have):
        new = {}
        for video in videos:
            key = video_key(video, film, self.by_title)
            if key and key.episode not in self.existing_parts and key not in have:
                new.setdefault(key, video)
        ordered = sorted(
            new.items(), key=lambda item: (item[0].episode, -item[0].quality)
        )
        code = film["code"]
        forwarded = False
        for batch in batched(ordered, 5):
            self.queue.check(code)
            # Re-check DB right before forwarding so videos added meanwhile are skipped.
            self.db.invalidate(code)
            fresh = self.db.get(code)
            if fresh and fresh.get("code") == code:
                fresh_have = {
                    VideoKey(code, ep, q) for ep, q in fresh.get("versions", [])
                }
                self.existing_parts.update(k.episode for k in fresh_have - have)
                have.update(fresh_have)
            pending = [
                (msg, key)
                for key, msg in batch
                if key.episode not in self.existing_parts and key not in have
            ]
            if not pending:
                continue
            forward_batch(self.client, self.target, self.db, pending)
            have.update(key for _, key in pending)
            forwarded = True
        return forwarded

    def direct(self, first, after, film, have, *, check_complete=True):
        # The source may deliver a whole series in one burst. Read only fresh
        # replies, and stop after consecutive quiet polls or a bounded window.
        messages = {first.id: first}
        quiet = 0
        cursor = after
        patience = 6 if (film["episodes"] or film.get("parts")) else 2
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
            if quiet >= patience:
                break
        self.store(messages.values(), film, have)
        if quiet < patience:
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
        self.seen_videos.clear()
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
        self._record_videos(latest)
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
            else:
                old_tabs = range_buttons(card)
                tab_range = next((r for r, b in old_tabs.items() if b is button), None)
                if tab_range:
                    fresh_tab = range_buttons(current).get(tab_range)
                    if fresh_tab:
                        card, button = current, fresh_tab
                elif next_page(card) is button:
                    fresh_next = next_page(current)
                    if fresh_next:
                        card, button = current, fresh_next
        latest = latest[0]
        self.queue.check(code)
        answered_alert = click_checked(button)
        collected = []
        try:
            result = wait_for(
                self.client,
                self.source,
                latest.id,
                matches,
                edited=card,
                seen=collected,
            )
        except NoSourceReply:
            if is_pending_button(button) or answered_alert is True:
                raise FilePreparing from None
            raise
        self._record_videos(collected)
        return result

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

    def _mark_gained(self, code, quality, gained):
        if quality is None:
            for ep in sorted(gained):
                self.queue.mark_part(code, ep)

    def series(self, card, film, have, quality=None, *, linked_id=None):
        code = film["code"]
        completed = self.queue.completed(code) if have and quality is None else set()
        seen = set()
        visited = set()
        mismatches = 0
        total_mismatches = 0
        pending_streak = 0
        skip_pending = False
        made_progress = False
        stop_pending = False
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
                gained = self._harvest(film, have)
                if gained:
                    made_progress = True
                    self._mark_gained(code, quality, gained)
                if ep in self.existing_parts or _has_episode(have, code, ep, quality):
                    continue
                if ep in completed and any(key.episode == ep for key in have):
                    continue
                pending_btn = is_pending_button(parts[ep])
                if skip_pending and pending_btn:
                    continue
                before_eps = {k.episode for k in have}
                try:
                    try:
                        self.fetch(card, parts[ep], film, ep, quality, have)
                    except errors.DataInvalidError:
                        refreshed = self.refresh_episode(card, code, ep)
                        if not refreshed or ep not in refreshed[1]:
                            raise errors.DataInvalidError(request=None)
                        card, updated = refreshed
                        parts.update(updated)
                        self.fetch(card, updated[ep], film, ep, quality, have)
                except FilePreparing:
                    extra = self._harvest(film, have)
                    if extra:
                        made_progress = True
                        self._mark_gained(code, quality, extra)
                    if _has_episode(have, code, ep, quality):
                        mismatches = 0
                        pending_streak = 0
                        continue
                    pending_streak += 1
                    limit = 3 if pending_btn else 5
                    if pending_streak >= limit:
                        skip_pending = True
                        has_ready_left = pending_btn and any(
                            rem not in seen
                            and rem not in self.existing_parts
                            and not is_pending_button(parts[rem])
                            for rem in parts
                        )
                        if not has_ready_left:
                            stop_pending = True
                            break
                    continue
                except UnmatchedReply:
                    extra = self._harvest(film, have)
                    if extra:
                        made_progress = True
                        self._mark_gained(code, quality, extra)
                    if _has_episode(have, code, ep, quality):
                        mismatches = 0
                        pending_streak = 0
                        continue
                    mismatches += 1
                    total_mismatches += 1
                    if mismatches >= 3 or total_mismatches >= 5:
                        raise
                    continue
                mismatches = 0
                pending_streak = 0
                gained = {k.episode for k in have} - before_eps
                if gained:
                    made_progress = True
                if not _has_episode(have, code, ep, quality):
                    continue
                self._mark_gained(code, quality, gained)
            if stop_pending:
                if not made_progress and not self.existing_parts and quality is None:
                    raise FilePreparing
                return self.complete(film, have) if quality is None else None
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
                and caption_episode(msg) == episode
            ):
                return True
            key = video_key(msg, film, self.by_title)
            return (
                key
                and key.episode == episode
                and (quality is None or key.quality == quality)
            )

        video = self.press(film["code"], card, button, matches)
        self._harvest(film, have, video)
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
            if status and status["notice_kind"] in WATCH and stopping and api:
                monitor(importer, stopping, api, status)
                if not stopping.is_set() and status["delay"] > 0:
                    state = import_state(importer.db, api)
                    if state["enabled"] and not state["delay"]:
                        continue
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
        except SourceDeleted:
            importer.history = None
            queue.finish(code, "review", "Manbada kino o‘chirilgan")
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
        if queue.slot == 2:
            upload_obs_once(client, target, queue.db)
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


def upload_obs_once(client, target, db):
    """Temporary low-RAM parallel HTTP->Telegram uploader for Obsessiya (code 2)."""
    import io
    import queue as pyqueue

    import requests
    from telethon import functions, helpers, types
    from telethon.tl.types import DocumentAttributeVideo

    def upload_parallel(url, size, file_name, q, workers=6, fetch=2 * 1024 * 1024):
        part_size = 512 * 1024
        part_count = (size + part_size - 1) // part_size
        file_id = helpers.generate_random_long()
        parts_q = pyqueue.Queue(maxsize=12)
        stop = threading.Event()

        def reader():
            http = requests.Session()
            http.headers["User-Agent"] = "Mozilla/5.0"
            pos = 0
            idx = 0
            buf = bytearray()
            try:
                while pos < size and not stop.is_set():
                    end = min(size - 1, pos + fetch - 1)
                    data = None
                    for attempt in range(8):
                        if stop.is_set():
                            return
                        try:
                            r = http.get(
                                url,
                                headers={"Range": f"bytes={pos}-{end}"},
                                timeout=30,
                            )
                            r.raise_for_status()
                            if len(r.content) != (end - pos + 1):
                                raise OSError("Short range read")
                            data = r.content
                            break
                        except Exception:
                            if attempt == 7:
                                raise
                            time.sleep(min(15, 2**attempt))
                    if data is None:
                        return
                    pos += len(data)
                    buf.extend(data)
                    while len(buf) >= part_size or (pos >= size and buf):
                        take = min(part_size, len(buf))
                        chunk = bytes(buf[:take])
                        del buf[:take]
                        while not stop.is_set():
                            try:
                                parts_q.put((idx, chunk), timeout=1)
                                idx += 1
                                break
                            except pyqueue.Full:
                                continue
                if not stop.is_set() and idx != part_count:
                    raise OSError(f"Part count mismatch: {idx} != {part_count}")
            except Exception as exc:  # noqa: BLE001 - forwarded to upload loop
                if not stop.is_set():
                    try:
                        parts_q.put(exc, timeout=2)
                    except pyqueue.Full:
                        pass
            finally:
                http.close()
                while True:
                    try:
                        parts_q.put(None, timeout=1)
                        break
                    except pyqueue.Full:
                        if stop.is_set():
                            break

        async def run_upload():
            ev_loop = client.loop
            sem = asyncio.Semaphore(workers)
            sent_bytes = 0
            last_pct = -10
            started = time.monotonic()
            errors_seen = []
            tasks = set()

            async def send_part(idx, part):
                nonlocal sent_bytes, last_pct
                try:
                    req = functions.upload.SaveBigFilePartRequest(
                        file_id, idx, part_count, part
                    )
                    for attempt in range(5):
                        if stop.is_set():
                            return
                        try:
                            ok = await client(req)
                            if not ok:
                                raise RuntimeError(f"Part {idx} rejected")
                            break
                        except errors.FloodWaitError as exc:
                            await asyncio.sleep(exc.seconds + 1)
                        except (OSError, errors.RPCError):
                            if attempt == 4:
                                raise
                            await asyncio.sleep(min(15, 2**attempt))
                    sent_bytes += len(part)
                    pct = int(sent_bytes * 100 / size) if size else 100
                    if pct >= last_pct + 10 or sent_bytes == size:
                        last_pct = pct
                        elapsed = max(0.1, time.monotonic() - started)
                        rate = sent_bytes / (1024 * 1024) / elapsed
                        print(f"OBS {q}p: {pct}% ({rate:.2f} MB/s)", flush=True)
                except Exception as exc:  # noqa: BLE001 - surface first error
                    errors_seen.append(exc)
                    stop.set()
                finally:
                    sem.release()

            t = threading.Thread(target=reader, daemon=True)
            t.start()
            try:
                while not errors_seen:
                    item = await ev_loop.run_in_executor(None, parts_q.get)
                    if item is None:
                        break
                    if isinstance(item, Exception):
                        errors_seen.append(item)
                        stop.set()
                        break
                    idx, part = item
                    await sem.acquire()
                    if errors_seen:
                        sem.release()
                        break
                    task = ev_loop.create_task(send_part(idx, part))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                if tasks:
                    await asyncio.gather(*tasks)
                if errors_seen:
                    raise errors_seen[0]
            finally:
                stop.set()
                while not parts_q.empty():
                    try:
                        parts_q.get_nowait()
                    except pyqueue.Empty:
                        break
                t.join(timeout=5)
            return types.InputFileBig(file_id, part_count, file_name)

        return client.loop.run_until_complete(run_upload())

    try:
        items = [
            (
                480,
                "https://s2.faylmovi.ru/tarjima_kinolar/Obsessiya_480.mp4",
                508804893,
                854,
                570,
            ),
            (
                720,
                "https://s6.faylmovi.ru/tarjima_kinolar/Obsessiya_720.mp4",
                1734232162,
                1280,
                854,
            ),
        ]
        db.invalidate("2")
        pending = [x for x in items if not db.media("2", 1, x[0])]
        if not pending:
            return
        poster = requests.get(
            "https://kinolar.tv/_ld/96/23470834.jpg",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        ).content
        for q, url, size, w, h in pending:
            db.invalidate("2")
            if db.media("2", 1, q):
                print(f"OBS {q}p: SKIPPED (already in DB)", flush=True)
                continue
            print(f"OBS {q}p: START parallel=6", flush=True)
            uploaded = upload_parallel(url, size, f"Obsessiya_{q}.mp4", q)
            db.invalidate("2")
            if db.media("2", 1, q):
                print(f"OBS {q}p: SKIPPED send (already in DB)", flush=True)
                continue
            thumb = io.BytesIO(poster)
            thumb.name = "poster.jpg"
            client.send_file(
                target,
                uploaded,
                caption=f"2 Obsessiya | {q}p | 1",
                thumb=thumb,
                mime_type="video/mp4",
                supports_streaming=True,
                attributes=[
                    DocumentAttributeVideo(
                        duration=6518, w=w, h=h, supports_streaming=True
                    )
                ],
            )
            for _ in range(30):
                db.invalidate("2")
                if db.media("2", 1, q):
                    print(f"OBS {q}p: SAVED", flush=True)
                    break
                time.sleep(1.5)
    except Exception as exc:  # noqa: BLE001 - temporary uploader must never stop worker
        print("OBS ERR:", type(exc).__name__, exc, flush=True)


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

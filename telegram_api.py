import io
import json
import os
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException

import requests

# Animated icons verified using getForumTopicIconStickers and AnimatedEmoji.
ICONS = {
    "🏆": "5312315739842026755",
    "🔎": "5309965701241379366",
    "🔥": "5312241539987020022",
    "❓": "5377316857231450742",
    "🏠": "5312486108309757006",
    "🎬": "5368653135101310687",
    "👑": "5357107601584693888",
    "📺": "5350513667144163474",
    "🪪": "5418115271267197333",
    "🔮": "5350367161514732241",
    "📝": "5373251851074415873",
    "👈": "5172620824733024749",
    "👉": "5172769263097741912",
    "❗️": "5379748062124056162",
    "✅": "5237699328843200968",
}


def button(icon, label, action, style="primary"):
    return {"text": f"{icon} {label}", "callback_data": action, "style": style}


def intro_entities(text):
    # Telegram uses UTF-16 code units for entity offsets.
    result = []
    for icon in ("🎬", "📺"):
        pos = text.find(icon)
        if pos >= 0:
            result.append(
                {
                    "type": "custom_emoji",
                    "custom_emoji_id": ICONS[icon],
                    "offset": len(text[:pos].encode("utf-16-le")) // 2,
                    "length": len(icon.encode("utf-16-le")) // 2,
                }
            )
    return result


class Telegram:
    def __init__(self, token):
        self.url = "https://api.telegram.org/bot" + token + "/"
        self.animated = True
        self.thread = threading.local()

    def request(self, method, data):
        if not hasattr(self.thread, "http"):
            self.thread.http = requests.Session()
        response = self.thread.http.post(
            self.url + method, json=data, timeout=(6, 40), allow_redirects=False
        )
        if response.status_code != 200:
            raise urllib.error.HTTPError(
                method,
                response.status_code,
                "Telegram",
                response.headers,
                io.BytesIO(response.content),
            )
        return response.json()["result"]

    def __call__(self, method, **data):
        rows = data.get("reply_markup", {}).get("inline_keyboard")
        if rows and self.animated:

            def decorate(btn):
                if " " in btn["text"]:
                    icon, label = btn["text"].split(" ", 1)
                    if icon in ICONS:
                        return dict(btn, text=label, icon_custom_emoji_id=ICONS[icon])
                return btn

            styled = [[decorate(btn) for btn in row] for row in rows]
            rich = dict(data, reply_markup={"inline_keyboard": styled})
            if data.get("text", "").startswith("🎬 Assalomu"):
                rich["entities"] = intro_entities(data["text"])
            try:
                return self.request(method, rich)
            except urllib.error.HTTPError as error:
                if error.code != 400:
                    raise
                result = self.request(method, data)
                self.animated = False
                print("Oddiy emoji rejimi.")
                return result
        return self.request(method, data)


def configure(api):
    me = api("getMe")
    if os.environ.get("WEBAPP_URL"):
        api(
            "setChatMenuButton",
            menu_button={
                "type": "web_app",
                "text": "Kinolar",
                "web_app": {"url": os.environ["WEBAPP_URL"]},
            },
        )
    api(
        "setMyCommands",
        commands=[
            {"command": cmd, "description": label}
            for cmd, label in [
                ("start", "🏠 Bosh menyu"),
                ("list", "🎬 Kino katalogi"),
                ("random", "🔮 Tasodifiy kino"),
                ("help", "❓ Yordam"),
                ("id", "🪪 Mening ID raqamim"),
                ("stop", "Xabarlardan chiqish"),
            ]
        ],
    )
    print("Bot ishga tushdi @" + me["username"], flush=True)


def process_batch(dispatch, updates):
    for update in updates:
        try:
            dispatch(update)
        except urllib.error.HTTPError as error:
            if error.code not in (400, 403):
                raise
            print("Telegram so‘rovni rad etdi", error.code)
        except Exception as error:  # noqa: BLE001 - isolate a malformed Telegram update
            print("Xabarni qayta ishlashda xato", type(error).__name__, flush=True)


def poll(api, dispatch):
    offset = 0
    ready = False
    workers = ThreadPoolExecutor(max_workers=5)
    while True:
        try:
            if not ready:
                configure(api)
                ready = True
            updates = api(
                "getUpdates",
                timeout=25,
                offset=offset,
                allowed_updates=["message", "callback_query"],
            )
            if updates:
                grouped = {}
                for update in updates:
                    item = update.get("callback_query") or update.get("message", {})
                    grouped.setdefault(item.get("from", {}).get("id"), []).append(
                        update
                    )
                jobs = [
                    workers.submit(process_batch, dispatch, batch)
                    for batch in grouped.values()
                ]
                for job in jobs:
                    job.result()
                offset = updates[-1]["update_id"] + 1
        except urllib.error.HTTPError as error:
            if error.code in (401, 404, 409):
                raise SystemExit(
                    "Token yoki faol bot nusxasini tekshiring: " + str(error.code)
                ) from None
            delay = 5
            if error.code == 429:
                delay = json.load(error).get("parameters", {}).get("retry_after", 5)
            time.sleep(delay)
        except (OSError, ValueError, HTTPException):
            print("Ulanish qayta tiklanmoqda...")
            time.sleep(5)

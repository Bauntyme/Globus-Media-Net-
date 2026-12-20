import hashlib
import hmac
import json
import os
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer

from bot import dispatch, handle, menu
from catalog import normalize, valid_code
from server import application, telegram_user
from telegram_api import Telegram

TOKEN = "test-token"
FILM = {
    "code": "001",
    "title": "O‘rik gullari",
    "poster": "",
    "banner": "",
    "holiday": False,
    "ready": True,
    "parts": 3,
    "info": {},
    "source": "https://uzmovi.net/film",
    "episodes": {
        "1": "https://uzmovi.net/ep1",
        "2": "https://uzmovi.net/ep2",
        "3": "https://uzmovi.net/ep3",
    },
    "versions": [[1, 1080], [1, 720], [3, 1080], [3, 720]],
}


def signed(uid=20, now=None):
    data = {
        "auth_date": str(int(time.time()) if now is None else now),
        "query_id": "abc",
        "user": json.dumps({"id": uid, "first_name": "Bobur"}),
    }
    raw = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(key, raw.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


def storage():
    db = Mock()
    db.get.side_effect = lambda c: FILM if c == "001" else None
    db.media.side_effect = lambda c, p, q: {"kind": "video", "file_id": f"item-{p}-{q}"}
    db.list.return_value = [FILM]
    db.home.return_value = {"featured": [FILM], "ready": [FILM]}
    db.upload.return_value = ("added", "O‘rik gullari")
    return db


class BotTest(unittest.TestCase):
    def test_bulk(self):
        from io import StringIO

        from import_videos import rows_from

        csv = "code,part,quality,kind,file_id\n001,3,720p,video,fake_id\n"
        self.assertEqual(
            rows_from(StringIO(csv)), [("001", 3, 720, "video", "fake_id")]
        )
        with self.assertRaises(ValueError):
            rows_from(StringIO(csv + "001,3,720p,video,duplicate\n"))
        with self.assertRaises(ValueError):
            rows_from(StringIO(csv.replace(",video,", ",document,")))

    def setUp(self):
        self.api = Mock()
        self.db = storage()

    def send(self, text="", user=20, **extra):
        handle(
            self.db,
            {
                "chat": {"type": "private", "id": user},
                "from": {"id": user},
                "text": text,
                **extra,
            },
            11,
            self.api,
        )
        return self.api.call_args.kwargs

    def test_code_and_title(self):
        self.assertTrue(valid_code("001"))
        for code in ["", "1.5", "۱۲", "-1", "1" * 13, None]:
            self.assertFalse(valid_code(code))
        self.assertEqual(normalize("O‘RIK"), normalize("O'rik"))
        self.assertIn("O‘rik", self.send("O'rik")["text"])
        first = self.send("001")
        self.assertEqual(first["video"], "item-1-1080")
        self.assertTrue(first["supports_streaming"])
        self.assertEqual(self.api.call_args.args[0], "sendVideo")
        self.assertEqual(
            first["reply_markup"]["inline_keyboard"][0][1]["callback_data"],
            "send:001:3:1080",
        )
        self.assertIn("topilmadi", self.send("000")["text"])

    def test_admin(self):
        self.send(user=11, video={"file_id": "id"}, caption="001 - | 720p | 3-qism")
        self.db.upload.assert_called_once_with(
            "001", "-", 3, 720, "video", "id", "", ""
        )
        for cap in ["001 - | 1p", "001 Film | 1080p | 0", "bad"]:
            self.send(user=11, video={"file_id": "x"}, caption=cap)
        self.db.upload.assert_called_once()
        self.send(user=2, video={"file_id": "x"}, caption="001 Film")
        self.db.upload.assert_called_once()
        self.send("/delete 001")
        self.db.delete.assert_not_called()
        self.send("/delete 001", 11)
        self.db.delete.assert_called_once_with("001")

    def test_forwarded_video(self):
        reply = {"video": {"file_id": "forwarded_id", "height": 720}}
        self.send("/bind 001 4", user=20, reply_to_message=reply)
        self.send(
            "/bind 001 4",
            user=11,
            reply_to_message={"document": {"file_id": "not_video"}},
        )
        self.send(user=11, document={"file_id": "file"}, caption="001 - | 720p | 4")
        self.db.upload.assert_not_called()
        self.send("/bind 001 4", user=11, reply_to_message=reply)
        self.db.upload.assert_called_once_with(
            "001", "-", 4, 720, "video", "forwarded_id", "", ""
        )

    def test_import_from_admin_and_play(self):
        movie = dict(
            FILM,
            code="9219",
            title="Ajrashaman",
            episodes={},
            parts=0,
            versions=[],
            _media={},
        )
        self.db.get.side_effect = lambda c: movie if c == "9219" else None

        def attach(code, ep, q, fid):
            if [ep, q] in movie["versions"]:
                return "exists", movie["title"]
            movie["versions"].append([ep, q])
            movie["_media"][ep, q] = {"kind": "video", "file_id": fid}
            return "added", movie["title"]

        self.db.attach_video.side_effect = attach
        for q in (480, 720):
            message = {
                "caption": f"\u2068🎬 Ajrashaman 2026\n📺 {q}p\n🔢 Kod: 9219\n🌐 uzmovi.net\u2069",
                "video": {"file_id": f"telegram-{q}", "height": 404},
                "forward_origin": {"type": "user"},
            }
            self.send(user=20, **message)
            self.assertNotIn([1, q], movie["versions"])
            self.assertIn("Qo‘shildi", self.send(user=11, **message)["text"])
            message["video"]["file_id"] = "duplicate"
            self.assertIn("Avval", self.send(user=11, **message)["text"])
        self.db.upload.assert_not_called()
        self.assertEqual(self.send("9219")["video"], "telegram-720")
        self.assertEqual(self.send("/start f9219_1_480")["video"], "telegram-480")

    def test_bind_widescreen(self):
        reply = {"video": {"height": 556, "file_id": "wide"}}
        self.send("/bind 001 2", user=11, reply_to_message=reply)
        self.db.upload.assert_not_called()
        self.send("/bind 001 2 720p", user=11, reply_to_message=reply)
        self.db.upload.assert_called_once_with(
            "001", "-", 2, 720, "video", "wide", "", ""
        )
        self.db.upload.reset_mock()
        reply["caption"] = "📺 480p"
        self.send("/bind 001 3", user=11, reply_to_message=reply)
        self.db.upload.assert_called_once_with(
            "001", "-", 3, 480, "video", "wide", "", ""
        )

    def test_auto_series(self):
        self.db.attach_video.return_value = ("added", "O‘rik gullari")
        for caption in (
            "🎬 O‘rik gullari · 3-qism\nKod: 001 · 720p",
            "Qism: 3\nKino kodi № 001",
            "3 qism https://uzmovi.net/drama/001-orik.html",
        ):
            self.send(user=11, video={"file_id": "v", "height": 720}, caption=caption)
            self.db.attach_video.assert_called_once_with("001", 3, 720, "v")
            self.db.attach_video.reset_mock()

    def test_unsafe_forward(self):
        for caption in (
            "",
            "2026 Free video",
            "Kod: 001",
            "Kod: 002 1-qism",
            "Kod: 001 3-qism 480p 720p",
            "Kod: 001 2-5-qism",
            "Kod: 001 0-qism",
            "Kod: 001 Kod: 003 1-qism",
            "Kod: 001 2-qism 111p",
        ):
            self.send(
                user=11,
                forward_origin={"type": "channel"},
                video={"file_id": "v", "height": 720},
                caption=caption,
            )
        self.send(
            user=11,
            has_protected_content=True,
            video={"file_id": "v"},
            caption="Kod: 001 1-qism 720p",
        )
        self.db.attach_video.assert_not_called()
        self.db.upload.assert_not_called()

    def test_metadata_only(self):
        self.db.get.side_effect = None
        self.db.get.return_value = dict(FILM, versions=[], ready=False)
        for command in ("001", "/start f001_1_link", "/start f001_1_1080"):
            msg = self.send(command)
            self.assertEqual(self.api.call_args.args[0], "sendMessage")
            self.assertIn("video hali mavjud emas", msg["text"])
            self.assertNotIn("http", str(msg))
        self.assertIn("/bind 001", self.send("001", user=11)["text"])

    def test_partial_series(self):
        self.db.get.side_effect = None
        self.db.get.return_value = dict(FILM, versions=[[4, 720], [5, 720]])
        first = self.send("001")
        self.assertEqual(first["video"], "item-4-720")
        self.assertEqual(self.api.call_args.args[0], "sendVideo")
        self.assertNotIn("1-qism", str(first))
        self.assertIn("5-qism", str(first))
        self.assertNotIn("url", str(first))

    def test_never_send_document(self):
        self.db.media.side_effect = None
        self.db.media.return_value = {"kind": "document", "file_id": "file"}
        res = self.send("001")
        self.assertNotIn("document", res)
        self.assertNotIn("url", str(res))
        self.assertEqual(self.api.call_args.args[0], "sendMessage")

    def test_numbered_buttons_and_quality(self):
        from catalog import resolve_code

        self.assertEqual(resolve_code("3"), "6012")
        self.db.get.side_effect = None
        self.db.get.return_value = dict(
            FILM,
            episodes={str(i): f"https://uzmovi.net/ep{i}" for i in range(1, 26)},
            versions=[[1, 1080], [1, 720], [4, 1080], [4, 720], [5, 720], [24, 1080]],
        )
        result = self.send("001")

        def button_data(message, label):
            return next(
                b["callback_data"]
                for row in message["reply_markup"]["inline_keyboard"]
                for b in row
                if b["text"].endswith(" " + label)
            )

        def press(data):
            handle(
                self.db,
                {"chat": {"type": "private", "id": 20}, "from": {"id": 20}},
                11,
                self.api,
                data,
            )
            return self.api.call_args.kwargs

        four = press(button_data(result, "4-qism"))
        self.assertEqual(four["video"], "item-4-1080")
        self.assertEqual(press(button_data(four, "720p"))["video"], "item-4-720")
        five = press(button_data(four, "5-qism"))
        self.assertEqual(five["video"], "item-5-720")
        self.assertNotIn("6-qism", str(five))
        self.assertEqual(press(button_data(five, "24-qism"))["video"], "item-24-1080")
        self.db.get.return_value = dict(
            FILM, versions=[[ep, 720] for ep in range(1, 25)]
        )
        page = press(button_data(self.send("001"), "Keyingi"))
        self.assertEqual(press(button_data(page, "24-qism"))["video"], "item-24-720")

    def test_callback(self):
        def click(data, chat=20):
            dispatch(
                self.db,
                {
                    "callback_query": {
                        "id": "req",
                        "message": {"chat": {"type": "private", "id": chat}},
                        "from": {"id": 20},
                        "data": data,
                    }
                },
                11,
                self.api,
            )

        click("pick:001:3")
        self.assertEqual(self.api.call_args_list[0].args[0], "answerCallbackQuery")
        self.assertIn("1080p", str(self.api.call_args.kwargs))
        click("send:001:3:720")
        self.assertEqual(self.api.call_args.kwargs["video"], "item-3-720")
        click("send:001:3:1080", 11)
        self.assertEqual(self.api.call_args.args[0], "answerCallbackQuery")

    def test_deep_links(self):
        self.assertEqual(self.send("/start f001_3_1080")["video"], "item-3-1080")
        self.assertEqual(self.send("/start f001_3_link")["video"], "item-3-1080")
        self.assertIn("mavjud emas", self.send("/start f001_2_1080")["text"])

    @patch.dict(os.environ, WEBAPP_URL="https://test.invalid")
    def test_miniapp_and_emoji(self):
        rows = menu(True)
        self.assertIn("web_app", rows[0][0])
        api = Telegram("test")
        api.request = Mock()
        api("sendMessage", reply_markup={"inline_keyboard": rows})
        for line in api.request.call_args.args[1]["reply_markup"]["inline_keyboard"]:
            for item in line:
                self.assertTrue(item["icon_custom_emoji_id"].isdigit())
                self.assertIn(item["style"], ["primary", "danger", "success"])
        api.request = Mock(side_effect=[HTTPError("", 400, "", {}, None), True])
        api("sendMessage", reply_markup={"inline_keyboard": rows})
        self.assertFalse(api.animated)
        self.assertIn(
            "🎬",
            api.request.call_args.args[1]["reply_markup"]["inline_keyboard"][0][0][
                "text"
            ],
        )

    def test_auth(self):
        self.assertEqual(telegram_user(signed(), TOKEN), 20)
        self.assertIsNone(telegram_user(signed(now=1), TOKEN))
        self.assertIsNone(telegram_user(signed() + "&auth_date=1", TOKEN))
        self.assertIsNone(telegram_user(signed(), "wrong"))
        self.assertIsNone(telegram_user(signed(now=int(time.time()) + 300), TOKEN))

    def test_intro(self):
        intro = self.send("/start")
        api = Telegram(TOKEN)
        api.request = Mock()
        api("sendMessage", **intro)
        items = api.request.call_args.args[1]["entities"]
        raw = intro["text"].encode("utf-16-le")
        self.assertEqual(
            [
                raw[2 * e["offset"] : 2 * (e["offset"] + e["length"])].decode(
                    "utf-16-le"
                )
                for e in items
            ],
            ["🎬", "📺"],
        )


class WebTest(unittest.IsolatedAsyncioTestCase):
    @patch.dict(os.environ, ADMIN_ID="11")
    async def test_render_webhook(self):
        async with TestClient(
            TestServer(application(self.db, self.api, TOKEN, "secret"))
        ) as client:
            payload = {
                "update_id": 1,
                "message": {
                    "chat": {"id": 20, "type": "private"},
                    "from": {"id": 20},
                    "text": "/id",
                },
            }
            self.assertEqual((await client.post("/telegram", json=payload)).status, 403)
            for _ in range(2):
                r = await client.post(
                    "/telegram",
                    headers={"X-Telegram-Bot-Api-Secret-Token": "secret"},
                    json=payload,
                )
                self.assertEqual(r.status, 200)
            self.api.assert_called_once()

    async def asyncSetUp(self):
        self.db = storage()
        self.api = Mock()
        self.client = TestClient(TestServer(application(self.db, self.api, TOKEN)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_send(self):
        req = {"auth": signed(), "chat_id": 999, "code": "001", "part": 3, "q": 1080}
        res = await self.client.post("/api/send", json=req)
        self.assertEqual(res.status, 200)
        self.assertEqual(self.api.call_args.kwargs["video"], "item-3-1080")
        self.assertEqual(self.api.call_args.kwargs["chat_id"], 20)
        self.assertEqual((await self.client.post("/api/send", json=req)).status, 429)
        self.api.assert_called_once()

    async def test_rejections(self):
        old = {"auth": signed(), "code": "001", "part": 1, "q": -1}
        self.assertEqual((await self.client.post("/api/send", json=old)).status, 400)
        for auth, expected in [("bad", 401), (signed(), 404)]:
            req = {"auth": auth, "code": "001", "part": 2, "q": 1080}
            self.assertEqual(
                (await self.client.post("/api/send", json=req)).status, expected
            )
        self.api.assert_not_called()

    async def test_no_secret_in_response(self):
        self.db.get.side_effect = None
        self.db.get.return_value = dict(
            FILM, _media={(1, 720): {"kind": "document", "file_id": "private_file_id"}}
        )
        gallery = await (await self.client.get("/api/home")).json()
        self.assertEqual(gallery["ready"][0]["code"], "001")
        self.assertNotIn("versions", gallery["ready"][0])
        for path in [
            "/.env",
            "/bot.py",
            "/telegram_api.py",
            "/live.log",
            "/movies.sqlite3",
        ]:
            self.assertEqual((await self.client.get(path)).status, 404)
        res = await self.client.get("/api/film/001")
        body = await res.json()
        self.assertEqual(body["numbers"], [1, 2, 3])
        self.assertNotIn("links", body)
        self.assertNotIn("documents", body)
        self.assertNotIn([1, 720], body["versions"])
        self.assertNotIn("private_file_id", str(body))
        self.assertNotIn("watch", body)
        self.assertEqual(
            (await self.client.get("/api/list?tab=movies&genre=xyz")).status, 400
        )
        self.assertEqual(
            (await self.client.get("/api/list?tab=movies&genre=india")).status, 200
        )
        self.assertNotIn("file_id", body)
        self.assertNotIn("source", body)
        self.assertEqual((await self.client.get("/api/list?tab=invalid")).status, 400)
        self.assertEqual((await self.client.get("/api/list?tab=ready")).status, 200)

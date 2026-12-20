import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bot import handle
from import_queue import Paused
from test_transfer import video

try:
    from import_worker import Importer
except ModuleNotFoundError as error:
    if error.name != "telethon":
        raise
    Importer = None


def card(code, *labels, part=""):
    buttons = [
        [
            SimpleNamespace(
                text=label, button=SimpleNamespace(), data=b"test", click=Mock()
            )
        ]
        for label in labels
    ]
    return SimpleNamespace(
        photo=True,
        video=False,
        out=False,
        noforwards=False,
        raw_text=f"🎬 Ajrashaman 2026 {part}\n🔢 Kod: {code}",
        buttons=buttons,
    )


@unittest.skipUnless(Importer, "Telethon kerak")
@patch("transfer_videos.time.sleep")
class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.db = Mock()
        self.queue = Mock()
        self.job = Importer(self.client, "source", "target", self.db, self.queue)
        self.db.get.return_value = {
            "code": "9219",
            "episodes": {},
            "parts": 0,
            "versions": [],
        }
        self.client.get_messages.return_value = [SimpleNamespace(id=40)]
        self.client.send_message.return_value.id = 41

    def test_two_qualities(self, _):
        poster = card("9219", "📥 720p", "📥 480p", "🎬 Katalogda ochish")
        hd, sd = video("9219", 720), video("9219", 480)
        self.client.iter_messages.side_effect = [
            [],
            [poster],
            [video("81", 720), hd],
            [sd],
        ]
        self.assertEqual(self.job.run_code("9219")[0], "done")
        self.client.send_message.assert_called_once_with("source", "9219")
        self.assertEqual(
            [c.args[1] for c in self.client.forward_messages.call_args_list], [hd, sd]
        )
        self.assertEqual(self.db.media.call_count, 2)
        poster.buttons[2][0].click.assert_not_called()
        self.client.download_media.assert_not_called()

    def test_resume(self, _):
        poster = card("9219", "📥 720p", "📥 480p")
        self.db.get.return_value["versions"] = [[1, 720], [1, 480]]
        self.client.iter_messages.return_value = [poster]
        self.assertEqual(self.job.run_code("9219")[0], "done")
        self.client.send_message.assert_not_called()
        self.client.forward_messages.assert_not_called()
        poster.buttons[0][0].click.assert_not_called()

    def test_missing_episode(self, _):
        self.db.get.return_value.update(episodes={"1": "a", "2": "b"}, parts=2)
        ep = video("9219", 720)
        ep.raw_text += " 1-qism"
        self.client.iter_messages.side_effect = [[card("9219", "1-qism")], [ep]]
        self.assertEqual(self.job.run_code("9219")[0], "review")
        self.db.media.assert_called_once_with("9219", 1, 720)

    def test_episode_qualities(self, _):
        self.db.get.return_value.update(episodes={"1": "a"}, parts=1)
        ep = card("9219", "📥 480p", "📥 720p", part="1-qism")
        hd, sd = video("9219", 720), video("9219", 480)
        hd.raw_text += " 1-qism"
        sd.raw_text += " 1-qism"
        self.client.iter_messages.side_effect = [
            [card("9219", "1-qism")],
            [ep],
            [sd],
            [hd],
        ]
        self.assertEqual(self.job.run_code("9219")[0], "done")
        self.assertEqual(self.db.media.call_count, 2)

    def test_no_approval(self, _):
        self.client.iter_messages.return_value = []
        self.queue.check.side_effect = Paused
        with self.assertRaises(Paused):
            self.job.run_code("9219")
        self.client.send_message.assert_not_called()

    def test_wrong_quality(self, _):
        self.client.iter_messages.side_effect = [[card("9219", "720p")]] + [
            [video("9219", 480)]
        ] * 5
        with self.assertRaises(RuntimeError):
            self.job.run_code("9219")
        self.client.forward_messages.assert_not_called()


class PermissionTest(unittest.TestCase):
    def test_admin_only(self):
        db = Mock()
        api = Mock()
        handle(
            db,
            {
                "chat": {"type": "private", "id": 20},
                "from": {"id": 20},
                "text": "/import start",
            },
            11,
            api,
        )
        db.cursor.assert_not_called()
        self.assertIn("admin", api.call_args.kwargs["text"])

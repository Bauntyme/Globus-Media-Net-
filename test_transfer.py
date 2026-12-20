import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from media_import import VideoKey
from transfer_videos import options, requested, transfer


def video(code, quality, **kwargs):
    return SimpleNamespace(
        raw_text=f"🎬 Kino 2026\n📺 {quality}p\n🔢 Kod: {code}",
        file=SimpleNamespace(height=556),
        video=True,
        buttons=None,
        photo=False,
        out=False,
        noforwards=kwargs.get("protected", False),
    )


class TransferTest(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.source = SimpleNamespace(id=1, bot=True)
        self.target = SimpleNamespace(id=2, bot=True)
        self.args = SimpleNamespace(limit=200, code={"9219"}, apply=False)
        self.db = Mock()
        self.db.read.side_effect = [
            [{"code": c, "episodes": False} for c in ["9219", "88"]],
            [{"code": "9219", "episode": 1, "quality": 480}],
        ]
        self.msg = video("9219", 720)
        self.client.iter_messages.return_value = [
            video("9219", 480),
            self.msg,
            video("9219", 720),
            video("9219", 1080, protected=True),
            video("88", 720),
            video("777", 720),
        ]

    @patch("builtins.print")
    def run_import(self, _output):
        transfer(self.client, self.source, self.target, self.db, self.args)

    def test_preview(self):
        self.run_import()
        self.client.forward_messages.assert_not_called()
        self.client.download_media.assert_not_called()

    @patch("transfer_videos.time.sleep")
    def test_apply_only_matching_new_video(self, _sleep):
        self.args.apply = True
        self.run_import()
        self.client.forward_messages.assert_called_once_with(
            self.target, self.msg, silent=True
        )
        self.db.media.assert_called_once_with("9219", 1, 720)

    @patch("transfer_videos.time.sleep")
    def test_no_confirmation_stops_batch(self, _sleep):
        self.db.media.return_value = None
        self.args.apply = True
        self.args.code = set()
        with self.assertRaises(RuntimeError):
            self.run_import()
        self.client.forward_messages.assert_called_once()

    def test_protected_archive(self):
        self.source.noforwards = True
        with self.assertRaises(ValueError):
            self.run_import()
        self.client.iter_messages.assert_not_called()

    @patch("transfer_videos.time.sleep")
    def test_batch_acknowledges_two_files_in_one_query(self, _sleep):
        self.args.apply = True
        self.args.batch = 5
        self.args.code = set()
        self.db.read.side_effect = [
            [{"code": c, "episodes": False} for c in ["9219", "88"]],
            [{"code": "9219", "episode": 1, "quality": 480}],
            [{"code": c, "episode": 1, "quality": 720} for c in ["9219", "88"]],
        ]
        self.client.forward_messages.return_value = [True, True]
        self.run_import()
        self.client.forward_messages.assert_called_once()
        self.assertEqual(len(self.client.forward_messages.call_args.args[1]), 2)
        self.db.media.assert_not_called()


class QualityCardTest(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.source = SimpleNamespace(bot=True)
        self.films = {"9219": {"episodes": False, "parts": False}}
        self.hd = SimpleNamespace(
            text="📥 720p", data=b"hd", button=SimpleNamespace(), click=Mock()
        )
        self.sd = SimpleNamespace(
            text="📥 480p", data=b"sd", button=SimpleNamespace(), click=Mock()
        )
        self.catalog = SimpleNamespace(
            text="🎬 Katalogda ochish", data=None, button=None, click=Mock()
        )
        self.card = SimpleNamespace(
            photo=True,
            video=False,
            out=False,
            noforwards=False,
            raw_text="🎬 Ajrashaman 2026\n🎭 Komediya\n🔢 Kod: 9219",
            buttons=[[self.hd], [self.sd], [self.catalog]],
        )

    def collect(self, apply):
        return list(
            requested(
                self.client,
                self.source,
                "9219",
                self.films,
                {VideoKey("9219", 1, 480)},
                apply,
            )
        )

    def test_existing_movie(self):
        self.client.iter_messages.return_value = [self.card, video("9219", 720)]
        self.assertEqual(len(self.collect(True)), 1)
        self.client.send_message.assert_not_called()
        self.hd.click.assert_not_called()
        self.sd.click.assert_not_called()
        self.catalog.click.assert_not_called()

    @patch("transfer_videos.time.sleep")
    def test_request_selected_missing_quality(self, _sleep):
        result = video("9219", 720)
        self.client.send_message.return_value.id = 45
        self.client.get_messages.return_value = [SimpleNamespace(id=46)]
        self.client.iter_messages.side_effect = [
            [],
            [self.card],
            [video("88", 720), video("9219", 480), result],
        ]
        self.assertEqual(self.collect(True), [result])
        self.client.send_message.assert_called_once_with(self.source, "9219")
        self.hd.click.assert_called_once()
        self.sd.click.assert_not_called()
        self.catalog.click.assert_not_called()

    @patch("builtins.print")
    def test_dry_run_and_invalid_callbacks(self, _print):
        self.client.iter_messages.return_value = [self.card]
        self.assertEqual(self.collect(False), [])
        self.client.send_message.assert_not_called()
        self.hd.click.assert_not_called()
        self.sd.click.assert_not_called()
        self.assertFalse(options(self.card, "88"))
        self.sd.data = None
        self.hd.button.requires_password = True
        self.assertFalse(options(self.card, "9219"))

    def test_series_label_from_telegram(self):
        from media_import import parse_video

        text = "🎬 Uzuklar hukmdori Qudrat uzuklari 3 mavsum\n1-qism\n📺 serial\n🔢 Kod: 9165\n🌐 uzmovi.net"
        self.assertEqual(
            parse_video(text, 720, lambda code: {"episodes": True}),
            VideoKey("9165", 1, 720),
        )

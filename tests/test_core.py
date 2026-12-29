"""Unit tests that need no Telegram credentials. Run from a temp dir:
PYTHONPATH=<repo> python -m unittest discover -s <repo>/tests
"""
import json
import os
import tempfile
import unittest

from tgcf.config import Config
from tgcf.plugins.mediainfo import (
    caption_has_media_info,
    format_media_info,
    parse_ffprobe,
    quality_label,
)
from tgcf.process_manager import pid_is_tgcf, rotate_logs, tail_logs
from tgcf.security import is_password_configured, redact_secrets, verify_password
from tgcf.utils import match, replace

FFPROBE_SAMPLE = {
    "format": {"duration": "5401"},
    "streams": [
        {
            "codec_type": "video", "codec_name": "hevc",
            "width": 1920, "height": 1080,
            "bits_per_raw_sample": "10", "color_transfer": "smpte2084",
        },
        {"codec_type": "audio", "tags": {"language": "mal"}},
        {"codec_type": "audio", "tags": {"language": "eng"}},
        {"codec_type": "audio", "tags": {"language": "mal"}},
        {"codec_type": "subtitle", "tags": {"language": "eng"}},
    ],
}

OLD_CONFIG = {
    "pid": 123,
    "theme": "dark",
    "login": {"API_ID": 12345, "API_HASH": "x", "user_type": 0,
              "phone_no": 91, "USERNAME": "", "SESSION_STRING": "",
              "BOT_TOKEN": "y"},
    "admins": [111, "bob"],
    "forwards": [{"con_name": "a", "use_this": True, "source": -1001,
                  "dest": [-1002, "@chan"], "offset": 0, "end": 0}],
    "show_forwarded_from": False,
    "mode": 0,
    "live": {"sequential_updates": False, "delete_sync": True,
             "delete_on_edit": ".deleteMe"},
    "past": {"delay": 500},
    "plugins": {
        "filter": {"check": False},
        "fmt": {"check": True, "style": "bold"},
        "mark": {"check": False, "image": "image.png", "position": 4,
                 "frame_rate": 15},
        "ocr": {"check": False},
        "replace": {"check": False, "text": {}, "text_raw": "", "regex": False},
        "caption": {"check": True, "header": "H", "footer": "F"},
        "sender": {"check": False, "user_type": 0, "BOT_TOKEN": "",
                   "SESSION_STRING": ""},
    },
    "bot_messages": {"start": "hi", "bot_help": "help"},
}


class MediaInfoTest(unittest.TestCase):
    def test_parse_and_format(self):
        block = format_media_info(parse_ffprobe(FFPROBE_SAMPLE))
        self.assertIn("🎬 1080p HEVC 10bit HDR", block)
        self.assertIn("⏳ 01:30:01", block)
        self.assertIn("🔊 Malayalam, English", block)
        self.assertIn("💬 English", block)
        self.assertTrue(caption_has_media_info(block))

    def test_unknown_fields_omitted(self):
        self.assertIsNone(format_media_info(parse_ffprobe({"streams": []})))
        block = format_media_info(parse_ffprobe({"streams": [
            {"codec_type": "video", "codec_name": "h264",
             "width": 1280, "height": 720}]}))
        self.assertEqual(block, "🎬 720p x264")

    def test_quality_portrait(self):
        self.assertEqual(quality_label(1080, 1920), "1080p")
        self.assertEqual(quality_label(854, 480), "480p")


class SecurityTest(unittest.TestCase):
    def test_password(self):
        self.assertFalse(is_password_configured(""))
        self.assertFalse(is_password_configured("tgcf"))
        self.assertTrue(verify_password("s3cret-long", "s3cret-long"))
        self.assertFalse(verify_password("wrong", "s3cret-long"))
        self.assertFalse(verify_password("tgcf", "tgcf"))

    def test_redact(self):
        data = {"login": {"API_HASH": "abc", "BOT_TOKEN": "tok", "API_ID": 1},
                "plugins": {"sender": {"SESSION_STRING": "sess"}},
                "forwards": [{"source": -1}]}
        redacted = redact_secrets(data)
        dumped = json.dumps(redacted)
        for secret in ("abc", "tok", "sess"):
            self.assertNotIn(secret, dumped)
        self.assertEqual(redacted["login"]["API_ID"], 1)
        self.assertEqual(data["login"]["API_HASH"], "abc")  # original untouched


class ConfigTest(unittest.TestCase):
    def test_old_config_compat_and_roundtrip(self):
        cfg = Config.model_validate(OLD_CONFIG)
        self.assertEqual(cfg.past.delay, 100)  # clamped
        self.assertEqual(cfg.plugins.mark.position, "4")
        self.assertFalse(cfg.plugins.mediainfo.check)  # new plugin defaults off
        self.assertTrue(cfg.autostart)
        again = Config.model_validate_json(cfg.model_dump_json())
        self.assertEqual(again.forwards[0].dest, [-1002, "@chan"])
        self.assertEqual(again.bot_messages.start, "hi")


class ProcessManagerTest(unittest.TestCase):
    def test_pid_verification(self):
        self.assertFalse(pid_is_tgcf(0))
        self.assertFalse(pid_is_tgcf(os.getpid()))
        self.assertFalse(pid_is_tgcf(99999999))

    def test_tail_and_rotate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "logs.txt")
            with open(path, "w") as f:
                f.write("\n".join(str(i) for i in range(100)) + "\n")
            self.assertEqual(tail_logs(path, 3), "97\n98\n99\n")
            rotate_logs(path, max_bytes=10)
            self.assertFalse(os.path.exists(path))
            self.assertTrue(os.path.exists(path + ".1"))


class RegexSafetyTest(unittest.TestCase):
    def test_invalid_regex(self):
        self.assertFalse(match("[unclosed", "text", regex=True))
        self.assertEqual(replace("[unclosed", "x", "text", regex=True), "text")
        self.assertTrue(match("h.llo", "hello", regex=True))
        self.assertEqual(replace("a", "b", "aaa", regex=False), "bbb")


if __name__ == "__main__":
    unittest.main()


class MediaInfoCheckpointTest(unittest.IsolatedAsyncioTestCase):
    """Smart partial scanning: append-only checkpoints, early stop."""

    def _make_tm(self, total_bytes, chunk=256 * 1024):
        from tgcf.plugin_models import FileType, MediaInfoConfig
        from tgcf.plugins.mediainfo import TgcfMediainfo

        state = {"yielded": 0, "downloads": 0}

        class FakeClient:
            def iter_download(self, media, request_size=None):
                state["downloads"] += 1

                async def gen():
                    sent = 0
                    while sent < total_bytes:
                        piece = b"x" * min(chunk, total_bytes - sent)
                        state["yielded"] += len(piece)
                        sent += len(piece)
                        yield piece

                return gen()

        class FakeFile:
            name = "movie.mkv"

        class FakeMessage:
            media = object()
            file = FakeFile()
            document = None
            video = object()

        class FakeTm:
            text = "Movie"
            file_type = FileType.VIDEO
            message = FakeMessage()
            client = FakeClient()

        plugin = TgcfMediainfo(MediaInfoConfig(check=True, max_probe_mb=4))
        return plugin, FakeTm(), state

    async def test_early_stop_reuses_bytes(self):
        plugin, tm, state = self._make_tm(total_bytes=8 * 1024 * 1024)
        probe_sizes = []

        async def fake_ffprobe(path):
            size = os.path.getsize(path)
            probe_sizes.append(size)
            if size < 1024 * 1024:  # first checkpoint: incomplete
                return {"streams": [{"codec_type": "video",
                                      "codec_name": "h264",
                                      "width": 1280, "height": 720}]}
            return FFPROBE_SAMPLE  # complete at 1MB

        plugin._run_ffprobe = fake_ffprobe
        result = await plugin.modify(tm)
        self.assertIn("🎬 1080p HEVC", result.text)
        self.assertEqual(probe_sizes, [256 * 1024, 1024 * 1024])
        self.assertEqual(state["downloads"], 1)  # never re-downloads
        self.assertLessEqual(state["yielded"], 1024 * 1024)  # early stop

    async def test_incomplete_scans_to_max_not_full_file(self):
        plugin, tm, state = self._make_tm(total_bytes=64 * 1024 * 1024)
        probe_sizes = []

        async def fake_ffprobe(path):
            probe_sizes.append(os.path.getsize(path))
            return {"streams": [{"codec_type": "video", "codec_name": "h264",
                                  "width": 1280, "height": 720}]}

        plugin._run_ffprobe = fake_ffprobe
        result = await plugin.modify(tm)
        self.assertIn("🎬 720p x264", result.text)
        self.assertEqual(
            probe_sizes, [256 * 1024, 1024 * 1024, 4 * 1024 * 1024]
        )
        self.assertLessEqual(state["yielded"], 4 * 1024 * 1024)

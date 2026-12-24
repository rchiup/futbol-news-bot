import os
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import buffer_publish
import editorial
import platform_strategy as strategy
import zernio_publish


class NativeDistribution(unittest.TestCase):
    def test_mix_and_final(self):
        now = datetime.now(timezone.utc)
        debate = dict(headline="Boca cuestiona el arbitraje")
        stat = dict(headline="River rompe un récord")
        history = [dict(debate, instagram_media_id=str(i), posted_at=now.isoformat()) for i in range(7)]
        ranked = editorial.publishing_order(history + [debate, stat], now, ("instagram",))
        self.assertIs(ranked[0], stat)
        final = dict(debate, fixture_final=True)
        self.assertIs(editorial.publishing_order(ranked+[final], now, ("instagram",))[0], final)

    def test_native_copy(self):
        row = dict(headline="Boca cuestiona el arbitraje", source="Olé",
                   caption="Boca cuestiona el arbitraje tras la derrota. El club pidió los audios del VAR.")
        self.assertEqual(strategy.video_script(row), row["caption"])
        self.assertEqual(strategy.youtube_title(row), row["headline"])
        for twitter in (True, False):
            copy = strategy.social_text(row, twitter)
            self.assertEqual(copy.count("#"), 1)
            self.assertNotIn("Fuente: Olé", copy)
        fb = strategy.discussion_text(row, row["caption"]+"\n\nFoto: Archivo")
        self.assertTrue(fb.startswith(row["caption"]))
        self.assertTrue(fb.endswith("Foto: Archivo"))
        self.assertTrue(strategy.tiktok_script(row).startswith("Boca"))

    @patch.dict(os.environ, {"BUFFER_API_KEY":"test", "BUFFER_TIKTOK_CHANNEL_ID":"test", "ZERNIO_API_KEY":"test"})
    @patch("publish_cooldowns.available",return_value=True)
    def test_tiktok_immediate_and_delayed_limit(self, _):
        error = "TikTok has detected a large number of posts published through the API"
        client = Mock()
        client.post.return_value.json.return_value = {"data":{"createPost":{"message":error}}}
        row = {}
        buffer_publish.buffer_tiktok(row, "https://example.org/a.mp4", "test", client)
        self.assertEqual(row["buffer_tiktok_error"], "daily_limit")
        client.get.return_value.json.return_value = {"post":{"status":"failed","error":error}}
        row = {"zernio_tiktok_id":"abc","zernio_tiktok_status":"scheduled"}
        zernio_publish.refresh(row,"tiktok",client)
        self.assertEqual(row["zernio_tiktok_error"], "daily_limit")

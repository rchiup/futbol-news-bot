import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, Mock

from PIL import Image

import community_replies as replies
import editorial
import football_features as f
import reels
import scorecards
import platform_strategy

NOW = datetime(2026,12,14,13,tzinfo=timezone.utc)


class Features(unittest.TestCase):
    def test_finite_archive_and_cards(self):
        queue = []
        for i in range(len(f.ARCHIVE)+1):
            day = NOW + timedelta(days=i)
            f.enqueue(queue,day)
            f.enqueue(queue,day)
        self.assertEqual(len(queue),len(f.ARCHIVE))
        with tempfile.TemporaryDirectory() as tmp:
            for row in queue:
                self.assertTrue(editorial.audience_allowed(row,("instagram",)))
                self.assertFalse(editorial.score_error(row) or editorial.copy_error(row)
                                 or editorial.identity_error(row) or editorial.certainty_error(row))
                self.assertIn(row["archive_era"][-4:],row["headline"])
                self.assertIn(row["archive_question"],platform_strategy.discussion_text(row))
                self.assertTrue(platform_strategy.tiktok_script(row))
                pages = f.slides(row,tmp,"CHAO FELICEVICH")
                self.assertEqual(len(pages),4)
                for path in pages:
                    with Image.open(path) as img:
                        self.assertEqual(img.size,(1080,1350))

    def test_calendar_dates(self):
        client = Mock()
        client.get.return_value.json.return_value = {"events":[]}
        with patch.dict(scorecards.LEAGUES,{"eng.1":"Premier League"},clear=True), tempfile.TemporaryDirectory() as tmp:
            scorecards.snapshot(NOW,client,Path(tmp)/"fixtures.json")
            for call in client.get.call_args_list:
                self.assertRegex(call.kwargs["params"]["dates"],r"^\d{8}$")

    def test_photos_stay_with_subject(self):
        base = "https://upload.wikimedia.org/wikipedia/commons/"
        photos = [dict(image_url=base+name,subject=subject) for name,subject in
                  [("a","Vidal"),("b","Messi"),("c","Vidal"),("c","Vidal")]]
        with patch("photo_bank.cached_options",return_value=photos), patch("photo_bank.load_bank"), \
             patch("portraits.download_portrait",return_value="portrait") as fetch:
            self.assertEqual(len(reels.scene_photos(dict(photo_used=True,portrait_info=photos[0]),Path("."),6)),1)
            self.assertEqual(fetch.call_args.args[0]["image_url"], base+"c")

    def test_safe_replies(self):
        row = dict(source="FIFA",instagram_media_id="123",posted_at=NOW.isoformat())
        self.assertFalse(replies.answer(row,"¿Fuente? visita mi perfil"))
        self.assertFalse(replies.answer(dict(row,headline="Grave lesión"),"fuente"))
        client=Mock()
        comments=[dict(id="99",text="fuente?",username="hincha",timestamp=NOW.isoformat())]
        client.post.return_value.status_code=200
        client.post.return_value.json.return_value={"id":"33"}
        with patch.object(replies,"instagram_api_settings",return_value=("1","token","facebook","https://graph.example")), \
             patch.object(replies,"verify_instagram_account",return_value={"id":"1"}), \
             patch.object(replies,"safe_get",return_value={"ok":True,"data":{"data":comments}}):
            self.assertEqual(replies.run([row],NOW,Mock(),client),"sent")
            self.assertEqual(replies.run([row],NOW,Mock(),client),"cooldown")
            self.assertEqual(client.post.call_count,1)
            self.assertNotIn("hincha",str(row))

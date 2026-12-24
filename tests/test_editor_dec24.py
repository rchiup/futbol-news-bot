import unittest
from unittest.mock import MagicMock, patch
from datetime import datetime
import editorial as e
import platform_strategy as ps
from quality_gate import photo_safe, certainty_error

class EditorialSafety(unittest.TestCase):
    def test_original_date(self):
        row = dict(published_at="2026-12-23T14:00:00Z", source_url="https://www.infobae.com/deportes/2026/06/16/francia-vs-senegal")
        self.assertTrue(e.old_original(row))
        self.assertFalse(e.old_original(dict(row, archive_era="2026")))
        self.assertTrue(e.old_original(dict(row, source_url="",original_publication="2026-06-16T00:00:00Z")))

    def test_attribution(self):
        row = dict(title="United must break transfer record",description="Manchester United probably need a new player",headline="Pochettino reconoce que necesita un fichaje")
        self.assertEqual(certainty_error(row),"opinion_as_statement")
        self.assertFalse(certainty_error(dict(row, headline="Según Football365, United debería fichar")))

    def test_portrait(self):
        row=dict(title="Independiente deja ir a Rodrigo Rey", headline="Rodrigo Rey sale del club",description="Santiago Mele podría reemplazarlo",visual_subject="Santiago Mele")
        self.assertFalse(photo_safe(dict(subject="Santiago Mele",image_url="x"),row))
        self.assertTrue(photo_safe(dict(subject="Rodrigo Rey",image_url="x"),row))

    def test_clean(self):
        row=dict(headline="River empató con Boca",caption="River empató con Boca. Datos: ESPN.",source="ESPN")
        for copy in (ps.social_text(row),ps.social_text(row,True),e.video_caption(row,row["caption"]),ps.discussion_text(row,row["caption"]),ps.instagram_caption(row,row["caption"])):
            self.assertNotIn("ESPN",copy)
        self.assertEqual(ps.public_copy("Según Olé, hay oferta.\nFuente: Olé\nFoto: Juan"),"Según Olé, hay oferta.\n\nFoto: Juan")

    def test_slots(self):
        def at(h):
            return datetime(2026,12,24,h,tzinfo=e.PUBLISH_TZ)
        queue=[dict(posted_at=at(1).isoformat())]
        with patch.object(e,"POSTS_PER_DAY",12):
            self.assertFalse(e.instagram_slot(queue,at(5)))
            self.assertTrue(e.instagram_slot(queue,at(9)))
            self.assertFalse(e.instagram_slot([dict(posted_at=at(9).isoformat())]*8,at(12)))
            self.assertTrue(e.instagram_slot(queue*11,at(22)))

    def test_half_hour_slots(self):
        start = datetime(2026,12,24,8,tzinfo=e.PUBLISH_TZ)
        queue = []
        with patch.object(e,"POSTS_PER_DAY",32):
            for i in range(32):
                now = start + e.timedelta(minutes=i*30)
                self.assertTrue(e.instagram_slot(queue,now))
                queue.append(dict(posted_at=now.isoformat()))
                self.assertFalse(e.instagram_slot(queue,now+e.timedelta(minutes=29)))
            self.assertEqual(e.rolling_post_count(queue,now),32)
            self.assertFalse(e.instagram_slot(queue,now+e.timedelta(minutes=29)))

    @patch.object(e,"article_allowed",return_value=True)
    def test_article_after_large_header(self,allowed):
        session=MagicMock()
        page=session.get.return_value.__enter__.return_value
        page.status_code=200
        page.headers={"Content-Type":"text/html"}
        page.iter_content.return_value=[b" "*1050000,b'<script type="application/ld+json">{"@type":"NewsArticle","articleBody":"Otro dato confirmado"}</script>']
        row=dict(source_url="https://www.ole.com.ar/nota")
        e.enrich_article(row,session)
        self.assertEqual(row["article_context"],"Otro dato confirmado")

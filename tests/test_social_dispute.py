import unittest
from unittest.mock import MagicMock, patch
import editorial
import key_facts
import platform_strategy as strategy
import retention

ROW = dict(title="El posteo navideño de Salah que desató la polémica y la banca de un ex Liverpool",
           description="El egipcio despertó críticas en Turquía y un ex compañero salió a respaldarlo.",
           headline="Criticaron a Salah por celebrar Navidad siendo musulmán",
           caption="A Salah lo criticaron por celebrar Navidad siendo musulmán. Compartió una foto familiar junto al árbol. Dejan Lovren le dejó cuatro corazones.",
           article_context="Criticaron a Salah por celebrar Navidad siendo musulmán. Dejan Lovren comentó con cuatro corazones la foto familiar.")


class ReactionTests(unittest.TestCase):
    def test_teaser_only(self):
        row = dict(ROW, article_context="", headline="Polémica de Salah: críticas turcas y defensa de ex Liverpool",
                   caption="Salah recibió críticas en Turquía. Un excompañero lo respaldó.")
        self.assertTrue(key_facts.missing_source(row))
        self.assertEqual(key_facts.error(row), "missing_reaction_source")
        self.assertFalse(strategy.hot_hook(row))
        self.assertTrue(retention.cover_error("Polémica Salah", row["headline"], row["caption"]))
        self.assertTrue(key_facts.error(dict(row, caption=row["caption"]+" El caso reaviva la tensión religiosa.")))

    def test_preserves_actual_response(self):
        self.assertFalse(key_facts.error(ROW))
        self.assertTrue(key_facts.error(ROW, ROW["caption"].split(".")[0]))
        self.assertTrue(key_facts.error(dict(ROW, caption="Un excompañero lo respaldó.")))
        self.assertTrue(key_facts.error(dict(ROW, caption="Dejan Lovren lo defendió.")))
        self.assertIn("cuatro corazones", strategy.tiktok_script(ROW))
        self.assertFalse(strategy.hot_hook(ROW))

    @patch("editorial.article_allowed", return_value=True)
    def test_only_review_links_from_article(self, allowed):
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {"Content-Type":"text/html"}
        response.iter_content.return_value = [b'<article><a href="https://www.instagram.com/p/FakeID123/?utm=test">Post</a></article><a href="https://instagram.com/p/OtherID/">']
        row = dict(ROW, source_url="https://www.ole.com.ar/test")
        editorial.enrich_article(row, session)
        self.assertEqual(row["instagram_review_links"], ["https://www.instagram.com/p/FakeID123/"])
        self.assertNotIn("photo_used", row)

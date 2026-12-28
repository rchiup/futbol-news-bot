"""Rai, 28 dic 2026: "esta mal traducida" (Ian Wright y Max Dowman) y sacar el crédito de la foto del texto."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import copy_lint
import copy_review
import editorial
import free_llm
import graphics
import portraits

PHOTO = {"subject": "Ian Wright", "license": "cc by 2.0", "license_url": "https://creativecommons.org/licenses/by/2.0/",
         "photographer": "Ronnie Macdonald from Chelmsford and Largs, United Kingdom", "credit_required": True, "share_alike": False,
         "file_page": "https://commons.wikimedia.org/wiki/File:Ian_Wright_from_Lee_Dixon_interview_1.jpg"}


def story(**extra):
    return {"id": "w", "title": "Ian Wright accuses Max Dowman of not doing 'the basics' as Arsenal trio slammed",
            "description": "Ian Wright has hit out at three Arsenal stars for their displays in the 1-1 draw with Crystal Palace and "
                           "accused teenager Max Dowman of failing to do the basics.",
            "article_context": "Wright told Sky Sports that Kai Havertz should be burying relatively simple chances.",
            "headline": "Ian Wright acusa a Max Dowman de no hacer los básicos",
            "caption": "Ian Wright acusó a Max Dowman de no hacer los básicos en el 1-1 del Arsenal. Dijo en Sky Sports que Havertz "
                       "debería burlear oportunidades simples.",
            "llm_provider": "openrouter", "ai_generated_at": "2026-12-28T18:06:58+00:00", "sport": "FUTBOL",
            "visual_entities": {"personas": ["Ian Wright", "Max Dowman"], "clubes": ["Arsenal"]}, **extra}


GOOD = {"headline": "Ian Wright critica a Max Dowman por fallar en lo básico",
        "caption": "Ian Wright criticó a Max Dowman por fallar en lo básico en el 1-1 del Arsenal. Dijo en Sky Sports que Havertz "
                   "tiene que meter esas ocasiones."}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        copy_review._calls = 0

    def review(self, row, answer=None, error=None):
        def generate(messages, session=None, validator=None, **_):
            if error:
                raise error
            try:
                return validator(dict(answer)), "groq"
            except ValueError as exc:
                raise free_llm.ContentRejected(str(exc)) from exc
        with patch.object(free_llm, "providers", return_value=["groq"]), patch.object(free_llm, "generate", side_effect=generate) as call:
            held = copy_review.run(row)
        return held, call.call_count

    def test_literal_translation_is_corrected_once(self):
        row = story()
        self.assertEqual(self.review(row, GOOD), ("", 1))
        self.assertEqual(row["headline"], GOOD["headline"])
        self.assertIn("burlear", row["copy_before_review"]["caption"])
        self.assertEqual(self.review(row, GOOD), ("", 0))

    def test_correction_cannot_add_names_or_figures(self):
        for bad in ({**GOOD, "caption": GOOD["caption"] + " Lo dijo después de 14 partidos."},
                    {**GOOD, "caption": GOOD["caption"] + " También apuntó contra Bukayo Saka."}):
            row = story()
            held, _ = self.review(row, bad)
            self.assertEqual(row["headline"], story()["headline"])
            self.assertEqual(held, "translated_phrase")

    def test_outage_only_holds_known_mistakes(self):
        self.assertEqual(self.review(story(), error=ValueError("Free LLMs unavailable"))[0], "translated_phrase")
        clean = {**story(), **GOOD}
        self.assertEqual(self.review(clean, error=ValueError("Free LLMs unavailable"))[0], "")
        self.assertNotIn("copy_review", clean)

    def test_owner_and_scores_are_not_touched(self):
        for extra in (dict(match_result=[{}]), dict(manual_requested=True), dict(llm_provider="manual_verified")):
            self.assertEqual(self.review(story(**extra), GOOD)[1], 0)

    def test_new_drafts_with_calques_are_rejected(self):
        self.assertEqual(copy_lint.lint_error(story()["headline"], "x", ""), "translated_phrase")
        self.assertFalse(copy_lint.translated(GOOD["headline"], GOOD["caption"]))


class NicknameTests(unittest.TestCase):
    def test_vasco_is_the_coach(self):
        source = "La chance de que Tiago Palacios refuerce al equipo del Vasco Arruabarrena. Lo de Boca hoy no está."
        self.assertEqual(copy_lint.lint_error("Agustín Alayes descarta Boca y apunta a Vasco para Tiago Palacios",
                                              "Palacios podría sumarse al Vasco.", source), "nickname_as_club")
        self.assertFalse(copy_lint.nickname_as_club("Boca busca a Tiago Palacios", "Es uno de los que pidió el Vasco Arruabarrena.", source))
        self.assertFalse(copy_lint.nickname_as_club("Arsenal ofertó por Breno Sales", "Vasco dijo que no.", "Vasco da Gama reject Arsenal bid"))


class PhotoCreditTests(unittest.TestCase):
    def test_credit_is_short_and_names_author_and_licence(self):
        self.assertEqual(portraits.photo_credit_on_image(PHOTO), "Foto: Ronnie Macdonald · CC BY 2.0 · Wikimedia Commons · editada")
        self.assertEqual(portraits.photo_credit_on_image({"license": "cc0"}), "")

    def test_card_prints_the_credit(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            photo = Path(temp) / "p.jpg"
            Image.new("RGB", (480, 640), (90, 90, 90)).save(photo)
            row = {**story(), **GOOD, "portrait_info": {**PHOTO, "entity_kind": "club"}}
            with patch.object(graphics, "_photo_credit") as credit:
                graphics.render_card(row, destination=Path(temp) / "a.jpg", portrait_path=photo)
                self.assertIn("Ronnie Macdonald", credit.call_args.args[1])
                credit.reset_mock()
                graphics.render_card({**row, "portrait_info": None}, destination=Path(temp) / "b.jpg")
                credit.assert_not_called()

    def test_only_youtube_keeps_links_in_the_description(self):
        row = {"photo_used": True, "portrait_info": PHOTO, "reel_quality": {"extra_credits": ["📷 Foto: Otra persona"]}}
        self.assertEqual(editorial.video_caption(row, "Texto."), "Texto.")
        described = editorial.video_caption(row, "Texto.", credits=True)
        self.assertIn("creativecommons.org", described)
        self.assertIn("Otra persona", described)

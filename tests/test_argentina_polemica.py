import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import copy_lint
import editorial
import graphics
import platform_strategy
import twitter_buffer


class ArgentineFocusTests(unittest.TestCase):
    def test_multi_sport_feeds_are_split_by_sport(self):
        self.assertEqual(editorial.infer_sport("Colapinto cierra el viernes del GP de Abu Dhabi de F1"), "F1")
        self.assertEqual(editorial.infer_sport("Cerúndolo avanza a cuartos en Miami"), "TENIS")
        self.assertEqual(editorial.infer_sport("Faustino Oro lidera el Campeonato Argentino de Ajedrez"), "OTRO")
        self.assertEqual(editorial.infer_sport("Talleres goleó 4-1 a River y va por Boca"), "FUTBOL")

    def test_argentine_stories_outrank_global_ones(self):
        river = {"title": "Gallardo apunta contra el arbitraje tras la derrota de River", "sport": "FUTBOL"}
        arsenal = {"title": "Arteta cuestiona el VAR tras el empate del Arsenal", "sport": "FUTBOL"}
        self.assertGreater(editorial.audience_focus(river), editorial.audience_focus(arsenal))
        self.assertGreater(editorial.story_weight(river), editorial.story_weight(arsenal))

    def test_colapinto_is_priority_and_ambiguous_words_are_not(self):
        self.assertGreaterEqual(editorial.audience_focus({"title": "Colapinto suma puntos y Alpine lo confirma", "sport": "F1"}), 90)
        self.assertEqual(editorial.audience_focus({"title": "Palermo vence al Bari en la Serie B", "sport": "FUTBOL"}), 0)

    def test_youtube_gives_argentina_two_of_every_three_slots(self):
        now = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)

        def sent(headline, hours):
            return {"id": headline, "headline": headline, "direct_youtube_id": headline,
                    "direct_youtube_status": "published",
                    "youtube_attempt_at": (now - timedelta(hours=hours)).isoformat()}

        boca = {"id": "b", "headline": "Riquelme recibe a Evra en Boca"}
        final = {"id": "f", "headline": "Newcastle 1-2 Manchester City", "fixture_final": True}

        def first(history, platform="youtube"):
            ranked = editorial.publishing_order(history + [final, boca], now, (platform,))
            return next(row["id"] for row in ranked if row in (final, boca))

        river, racing = sent("River presenta un refuerzo", 4), sent("Racing vende a su figura", 8)
        arsenal = sent("Arsenal busca un delantero", 4)
        self.assertEqual(first([]), "b")
        self.assertEqual(first([arsenal, racing]), "b")
        self.assertEqual(first([river, racing]), "f")
        self.assertEqual(first([], "tiktok"), "f")

    def test_prompt_is_rioplatense_and_keeps_fact_rules(self):
        prompt = editorial.ai_messages({"title": "x", "description": "y"})[0]["content"]
        for needle in ("rioplatense", "arquero (no portero)", "MUY POLÉMICO", "Nunca inventes", "handball = mano",
                       "Prohibido 'Ex Xeneize'", "No inventes resultados"):
            self.assertIn(needle, prompt)


class CopyLintTests(unittest.TestCase):
    def test_safe_fixes(self):
        fixed = copy_lint.tidy("El el portero de Boca respondió:que pasa? Kudus manejó dentro del área", "Kudus handled it")
        self.assertEqual(fixed, "El arquero de Boca respondió: ¿que pasa? Kudus hizo mano dentro del área")
        self.assertEqual(copy_lint.tidy("Colo Colo  venció a la U"), "Colo Colo venció a la U")

    def test_rejects_unnamed_and_cut_headlines(self):
        self.assertEqual(copy_lint.lint_error("Ex Xeneize triunfa con Alianza Lima y lo celebra", "Ganó el título.", ""),
                         "unnamed_protagonist")
        self.assertEqual(copy_lint.lint_error("Arsenal considera vender a Kai Havertz al Bayern por", "x" * 70, ""),
                         "headline_cut_mid_phrase")

    def test_polemic_words_need_source_support(self):
        self.assertEqual(copy_lint.lint_error("Baile de Boca: le ganó 2-1 a Racing", "Boca ganó 2-1 a Racing.", "Boca 2-1 Racing"),
                         "unsupported_baile")
        self.assertEqual(copy_lint.lint_error("Baile de Boca: le ganó 4-0 a Racing", "Boca ganó 4-0 a Racing.", "Boca 4-0 Racing"), "")
        self.assertEqual(copy_lint.lint_error("Riquelme estalló contra el arbitraje de Boca", "Riquelme criticó al árbitro.",
                                              "Riquelme criticized the referee", ["Juan Román Riquelme"]), "unsupported_furia")
        self.assertEqual(copy_lint.lint_error("Papelón de River: cayó 0-3 ante Platense", "River perdió 0-3.", "River 0-3 Platense"), "")

    def test_validator_applies_lint(self):
        item = {"id": "x", "title": "Boca beat Racing 2-1", "description": "Boca won 2-1 against Racing at La Bombonera.",
                "source": "ESPN"}
        result = {"headline": "Baile de Boca: le ganó 2-1 a Racing en la Bombonera",
                  "caption": "Boca le ganó 2-1 a Racing en la Bombonera y sigue arriba en el Torneo Clausura de la Liga Profesional.",
                  "visual_subject": "", "personas": [], "clubes": ["Boca", "Racing"]}
        with self.assertRaisesRegex(ValueError, "unsupported_baile"):
            editorial.validate_llm_copy(result, item)


class HookAndCardTests(unittest.TestCase):
    def test_debate_questions_match_the_story(self):
        self.assertEqual(platform_strategy.hot_hook({"headline": "Papelón de River: cayó 0-3 en el Monumental", "caption": "x"}),
                         "¿Papelón o exageran?")
        self.assertFalse(platform_strategy.hot_hook({"headline": "Messi dio una asistencia en la despedida de Tevez"}))
        self.assertIn("acuerdo", platform_strategy.hot_hook({"headline": "Boca presentó a su nuevo sponsor en la Bombonera", "caption": "x"}))
        self.assertFalse(platform_strategy.hot_hook({"headline": "Leandro Paredes sufrió una lesión muscular", "caption": "x"}))

    def test_debate_options_and_club_palette(self):
        self.assertEqual(graphics.debate_options("¿Penal o regalo del año?"), ("PENAL", "REGALO DEL AÑO"))
        self.assertEqual(graphics.debate_options("¿De qué lado estás?"), ())
        boca, _ = graphics.club_palette("Boca ganó el clásico", (88, 212, 234))
        self.assertEqual(boca, (255, 209, 0))
        for story in ("River perdió", "Talleres ganó", "Chelsea empató", "San Lorenzo cayó"):
            accent, _ = graphics.club_palette(story, (88, 212, 234))
            self.assertGreaterEqual(graphics._contrast(accent, graphics.BASE), 4.0, story)

    def test_typographic_card_shows_debate_panel(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "card.jpg"
            graphics.render_card({"id": "deb", "category": "ACTUALIDAD", "source": "Olé Argentina",
                                  "headline": "Papelón de River: cayó 0-3 en el Monumental ante Platense",
                                  "caption": "River perdió 0-3 ante Platense en el Monumental."}, destination=path)
            with Image.open(path) as im:
                self.assertEqual(im.size, (1080, 1350))
                # The white debate panel sits in the lower third.
                self.assertGreater(sum(im.convert("RGB").getpixel((540, 1100))), 700)


class FrequencyTests(unittest.TestCase):
    def test_twitter_gap_is_configurable(self):
        now = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
        queue = [{"twitter_attempt_at": (now - timedelta(minutes=70)).isoformat(), "buffer_twitter_status": "sent"}]
        with patch.dict(os.environ, {"ENABLE_TWITTER": "true"}), \
                patch.object(twitter_buffer.buffer_publish, "configured", return_value=True), \
                patch.object(twitter_buffer.publish_cooldowns, "available", return_value=True):
            with patch.dict(os.environ, {"TWITTER_GAP_MINUTES": "60"}):
                self.assertTrue(twitter_buffer.due(queue, now))
            with patch.dict(os.environ, {"TWITTER_GAP_MINUTES": "90"}):
                self.assertFalse(twitter_buffer.due(queue, now))


if __name__ == "__main__":
    unittest.main()

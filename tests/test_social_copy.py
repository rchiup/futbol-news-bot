import unittest
from platform_strategy import social_text, discussion_text


class SocialCopy(unittest.TestCase):
    def test_context(self):
        row = dict(headline="Arteta defiende el penal polémico", source="ESPN",
                   caption="Arsenal cortó una racha de cuatro empates. El VAR revisó la jugada.")
        for text in (social_text(row, True), discussion_text(row)):
            self.assertIn("cuatro empates", text)
            self.assertIn("#Arsenal", text)
            self.assertIn("Fuente: ESPN", text)
            self.assertEqual(text.count("?"), 1)
            self.assertIn("regalo", text)

    def test_focus(self):
        row = dict(headline="Redknapp critica a Madueke", caption="Arsenal necesita un refuerzo.")
        self.assertIn("Crítica justa", social_text(row, True))
        self.assertNotIn("titular", discussion_text(row))

    def test_sensitive_and_limits(self):
        row = dict(headline="Boca confirma lesión tras el clásico", caption="El jugador sigue en el hospital.")
        self.assertNotIn("?", discussion_text(row))
        row["caption"] = "Texto " * 60 + "completo."
        text = social_text(row, True)
        self.assertNotIn("Texto", text)
        self.assertLessEqual(len(text), 280)

import unittest
from platform_strategy import social_text, discussion_text


class SocialCopy(unittest.TestCase):
    def test_context(self):
        row = dict(headline="Arteta defiende el penal polémico", source="ESPN",
                   caption="Arsenal cortó una racha de cuatro empates. El VAR revisó la jugada.")
        for text in (social_text(row, True), discussion_text(row)):
            self.assertIn("cuatro empates", text)
            self.assertIn("#Arsenal", text)
            self.assertNotIn("Fuente: ESPN", text)
            self.assertEqual(text.count("?"), 1)
            self.assertIn("¿Era penal o lo regalaron?", text)

    def test_focus(self):
        row = dict(headline="Redknapp critica a Madueke", caption="Arsenal necesita un refuerzo.")
        self.assertIn("¿Tiene razón o se pasó?", social_text(row, True))
        self.assertNotIn("titular", discussion_text(row))

    def test_sensitive_and_limits(self):
        row = dict(headline="Boca confirma lesión tras el clásico", caption="El jugador sigue en el hospital.")
        self.assertNotIn("?", discussion_text(row))
        row["caption"] = "Texto " * 60 + "completo."
        text = social_text(row, True)
        self.assertNotIn("Texto", text)
        self.assertLessEqual(len(text), 280)

    def test_topics_by_platform(self):
        row = dict(headline="Laporta rechaza oferta por Yamal",
                   caption="Joan Laporta confirmó que el Barcelona rechazó una oferta del PSG.",
                   visual_entities={"personas": ["Joan Laporta"]})
        self.assertTrue(social_text(row, True).endswith("#LamineYamal #FCBarcelona"))
        self.assertTrue(discussion_text(row).endswith("#LamineYamal"))
        self.assertEqual(discussion_text(row).count("#"), 1)

    def test_specific_archive_and_aliases(self):
        row = dict(headline="Chile ganó su primera Copa América", caption="Chile venció por penales.")
        self.assertTrue(social_text(row, True).endswith("#Chile #CopaAmerica"))
        row = dict(headline="Messi vuelve al Inter Miami", caption="Lionel Messi ya entrena.",
                   visual_entities={"personas": ["Lionel Messi"]})
        self.assertTrue(social_text(row, True).endswith("#Messi #InterMiami"))
        self.assertNotIn("#Chile ", social_text(dict(headline="Colo Colo ganó la Copa Chile"), True))

    def test_drop_extra_tag_before_text(self):
        title = "Liverpool y Arsenal " + "a" * 245
        post = social_text(dict(headline=title), True)
        self.assertEqual(post, title + "\n\n#Liverpool")

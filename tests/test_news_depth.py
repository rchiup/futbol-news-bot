import unittest
from editorial import depth_error, rss_detail
from platform_strategy import social_text, tiktok_script, hot_hook


class NewsDepth(unittest.TestCase):
    def test_article(self):
        self.assertEqual(rss_detail({"summary":"Boca ganó", "content":[{"value":"<p>Boca ganó 2-0 ante Racing en Mendoza.</p>"}]}), "Boca ganó 2-0 ante Racing en Mendoza.")

    def test_unsupported(self):
        self.assertEqual(depth_error("Oferta por 25 millones", "El club espera una respuesta.", "250 millones"), "unsupported_amount")
        self.assertFalse(depth_error("Oferta por 25 millones", "El club espera una respuesta.", "25 millones"))

    def test_repetition(self):
        self.assertEqual(depth_error("Messi vuelve", "Messi recibió una ovación en la cancha. En la cancha Messi recibió una ovación.", ""), "repeated_detail")

    def test_no_forced_debate(self):
        row = dict(headline="Arsenal vuelve a Primera Nacional por penales",
                   caption="Arsenal venció a Camioneros por penales. El global terminó 1-1.")
        self.assertFalse(hot_hook(row))
        self.assertIn("global terminó 1-1", tiktok_script(row))
        self.assertNotIn("¿", social_text(row))

    def test_complete_context(self):
        row = dict(headline="Messi marca en la despedida de Tevez", source="Olé",
                   caption="Messi marcó de cabeza en la despedida de Tevez. También dio una asistencia.")
        for result in (social_text(row,True),social_text(row),tiktok_script(row)):
            self.assertIn("asistencia",result)
            self.assertNotIn("¿Acierto o error?",result)

    def test_long_threads(self):
        row = dict(headline="River confirmó su equipo",source="Olé",caption="River confirmó su equipo para el domingo. " + "Una oración completa. "*25)
        post = social_text(row)
        self.assertIn("domingo.",post)
        self.assertNotIn("Fuente: Olé",post)
        self.assertLessEqual(len(post),500)

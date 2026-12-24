import unittest
from unittest.mock import patch
import editorial
import key_facts
import platform_strategy
import quality_gate


class KeyFacts(unittest.TestCase):
    def setUp(self):
        self.row = dict(title="Las cifras oficiales de hinchas de Boca en la final",
                        headline="Boca ratifica su dominio en la final",
                        description="La Alcaldía de Barranquilla informó los resultados del relevamiento turístico en la ciudad durante la final.",
                        caption="Las cifras oficiales de hinchas de Boca superan el promedio histórico. La presencia fue masiva.")

    def test_boca(self):
        self.assertTrue(key_facts.missing_source(self.row))
        self.assertEqual(quality_gate.copy_error(self.row), "missing_key_fact")
        for fake in ("Boca ganó 3-0 en 2026.", "La final de 2026 reunió a muchos hinchas.",
                     "Hubo 35.000 hinchas de Boca.", "La presencia de Boca fue histórica."):
            self.assertTrue(quality_gate.copy_error(dict(self.row, caption=fake)))

    @patch("editorial.free_llm.providers",return_value=["local"])
    @patch("editorial.free_llm.generate")
    @patch("editorial.enrich_article")
    def test_missing_after_enrichment(self, enrich, generate, providers):
        self.assertIsNone(editorial.draft_with_ai(self.row))
        enrich.assert_called_once()
        generate.assert_not_called()
        self.assertEqual(self.row["review_reason"], "missing_source_fact")

    def test_crowd(self):
        row = dict(self.row, article_context="Hubo 32.000 hinchas de Boca y 54.000 entradas en total.",
                   caption="La ciudad recibió a 32 mil hinchas de Boca en la final. La Alcaldía hizo el relevamiento.")
        self.assertFalse(quality_gate.copy_error(row))
        self.assertFalse(key_facts.missing_source(row))
        self.assertTrue(quality_gate.copy_error(dict(row,caption="Hubo 54.000 hinchas de Boca.")))
        self.assertTrue(quality_gate.copy_error(dict(row,caption="Hubo 32.000 hinchas de Boca, por encima del promedio histórico.")))
        self.assertTrue(key_facts.error(row,row["headline"]))
        self.assertIn("32 mil",platform_strategy.social_text(row,True))
        self.assertIn("32 mil",platform_strategy.tiktok_script(row))

    def test_other_promises(self):
        for title, wrong, right in (
            ("Confirmadas las sanciones para dos jugadores de River", "River ganó 4-0 y terminó con 10 jugadores.", "Pérez y Silva recibieron dos fechas de suspensión."),
            ("El porcentaje de triunfos de Boca", "Boca ganó en 2026.", "Boca ganó el 75% de sus partidos."),
            ("El récord de goles de River", "El delantero tiene 19 años.", "El delantero llegó a 34 goles."),
            ("Facturación récord y pérdidas del Barcelona", "Barcelona facturó 900 millones y tuvo pérdidas.", "Barcelona facturó 900 millones y tuvo pérdidas de 15 millones."),
            ("Qué dijo Romero del cruce con Boca", "Romero habló del partido y se refirió al cruce.", "Romero pidió jugar en su estadio."),
            ("Por qué se fue el entrenador", "El entrenador se fue del equipo.", "El entrenador se fue porque recibió otra oferta.")):
            row = dict(title=title, description=right)
            self.assertTrue(key_facts.error(dict(row, caption=wrong)), title)
            self.assertFalse(key_facts.error(dict(row, caption=right)), title)

    def test_no_unrelated_number_requirement(self):
        self.assertFalse(key_facts.error(dict(title="Boca cambia de entrenador",caption="Boca confirmó la salida del DT.")))

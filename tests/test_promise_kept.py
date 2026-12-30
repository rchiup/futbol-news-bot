"""Rai, 30 dic 2026: "No sale q dijo el bayern po"."""
import unittest

import editorial
import key_facts
from quality_gate import certainty_error

KANE = {"title": "Bayern Munich make pointed Harry Kane post as Cristiano Ronaldo, Kylian Mbappe and Lamine Yamal win awards",
        "description": "Bayern Munich were quick to respond on social media in 2026. Mbappe and Yamal clinched awards while Kane was left empty-handed.",
        "sport": "FUTBOL"}
POST = {"headline": "Bayern Munich responde a la exclusión de Harry Kane",
        "caption": "Harry Kane, reciente ganador del Ballon d'Or, no recibió ningún premio en los Globe Soccer Awards, donde Kylian Mbappe "
                   "y Lamine Yamal se llevaron los trofeos. Mbappe fue coronado como el Mejor Jugador del año calendario 2026."}


class PromiseTests(unittest.TestCase):
    def test_kane_post_is_rejected(self):
        self.assertEqual(key_facts.error({**KANE, **POST}), "missing_answer")
        with self.assertRaisesRegex(ValueError, "missing_answer"):
            editorial.validate_llm_copy({**POST, "personas": ["Harry Kane"]}, KANE)

    def test_the_answer_or_an_honest_title_passes(self):
        self.assertFalse(key_facts.unkept_promise(POST["headline"], 'Bayern publicó fotos de Kane con el Balón de Oro y escribió "Una noche que nunca olvidaremos".'))
        self.assertEqual(key_facts.error({**KANE, "headline": "Harry Kane se fue sin premios de los Globe Soccer Awards", "caption": POST["caption"]}), "")

    def test_losing_an_award_is_not_an_exclusion(self):
        self.assertEqual(key_facts.error({**KANE, "headline": "Polémica por la exclusión de Harry Kane en los premios", "caption": POST["caption"]}),
                         "unsupported_exclusion")
        left_out = {**KANE, "description": "Kane was left out of the squad."}
        self.assertEqual(key_facts.error({**left_out, "headline": "Polémica por la exclusión de Harry Kane del plantel", "caption": POST["caption"]}), "")

    def test_real_statements(self):
        for headline, caption, unkept in (
                ("Paratici rompe el silencio y aclara futuro de Mastantuono", "El dirigente abordó la situación sin dar una decisión definitiva.", True),
                ("Riquelme habla sobre el plantel de Boca", "Riquelme explicó que Paredes no se vende y que Merentiel tiene contrato.", False),
                ("Otamendi manda mensaje a River tras vencer a Lanús", 'El mensaje dice "Vamos a dejar la vida por ustedes".', False),
                ("Marmoush responde a De Zerbi con gol", "Omar Marmoush anotó a los 4 minutos contra Brighton.", False),
                ("Marmoush responde con un gol a De Zerbi", "Omar Marmoush anotó a los 4 minutos contra Brighton.", False)):
            self.assertEqual(key_facts.unkept_promise(headline, caption), unkept, headline)

    def test_awards_are_not_matches(self):
        self.assertEqual(editorial.category_for(KANE["title"]), "ACTUALIDAD")
        self.assertEqual(editorial.category_for("Arsenal beat Chelsea 2-0"), "PARTIDOS")

    def test_club_refusal_is_not_the_players(self):
        item = {"title": "El dilema Merentiel: por qué Boca no aceptó venderlo", "visual_entities": {"clubes": ["Boca Juniors"]}}
        self.assertEqual(certainty_error({**item, "headline": "Miguel Merentiel rechazó una oferta de México"}), "wrong_decider")
        self.assertEqual(certainty_error({**item, "headline": "Boca rechazó una oferta de México por Merentiel"}), "")

    def test_long_rss_reports_are_kept(self):
        self.assertEqual(len(editorial.rss_detail({"summary": "Resumen.", "content": [{"value": "palabra " * 600}]})), 3000)


if __name__ == "__main__":
    unittest.main()

"""Rai, 28 dic 2026: "no sale qn es el wn po el dato clave" (Botafogo y Gastón Benedetti) y el caso Vinicius."""
import json
import unittest

import copy_review
import editorial
import named_people
from quality_gate import certainty_error, copy_error

BOTAFOGO = {
    "id": "b", "sport": "FUTBOL", "source": "Olé Argentina",
    "title": "Tras el descenso, Botafogo sumó a un finalista de Libertadores con Estudiantes para volver a Primera",
    "description": "El Fogao cerró un nuevo refuerzo con el objetivo de tener un paso fugaz por la Serie B.",
    "source_url": "https://www.ole.com.ar/futbol-internacional/america/botafogo-estudiantes-gaston-benedetti-refuerzo-brasileirao-descenso_0_KKRmV7sSed.html",
}
CLUBS = {"clubes": ["Botafogo", "Estudiantes"]}
HIDDEN = {"headline": "Botafogo incorpora a exfinalista de Libertadores de Estudiantes",
          "caption": "Botafogo cerró la incorporación de un exfinalista de la Libertadores que jugó en Estudiantes. "
                     "El refuerzo busca ayudar al Fogão a volver a la Serie A tras el descenso."}


def named(name):
    return {"headline": f"Botafogo suma a {name} para volver a Primera",
            "caption": f"Botafogo cerró la llegada de {name}, finalista de la Libertadores con Estudiantes. "
                       "El club descendió y quiere que su paso por la Serie B sea corto.", "personas": [name], **CLUBS}


VINICIUS = {
    "title": "Mourinho reaches decision on selling Vinicius to Arsenal as £100m price tag set for third left wing option",
    "description": "Mourinho has made up his mind on selling Vinicius to Arsenal in January.",
    "article_context": "Flashscore now claim that Mourinho ‘ wants him around for the second half of the season when trophies are up for grabs’.",
}


class ProtagonistTests(unittest.TestCase):
    def test_link_gives_the_name(self):
        self.assertEqual(named_people.link_words(BOTAFOGO), "botafogo estudiantes gaston benedetti refuerzo brasileirao descenso")
        sent = json.loads(editorial.ai_messages(BOTAFOGO)[1]["content"])
        self.assertIn("gaston benedetti", sent["link_words"])

    def test_mystery_signing_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "hidden_protagonist"):
            editorial.validate_llm_copy({**HIDDEN, **CLUBS}, BOTAFOGO)
        self.assertEqual(copy_error({**BOTAFOGO, **HIDDEN}), "hidden_protagonist")

    def test_name_from_the_link_is_accepted(self):
        self.assertIn("Benedetti", editorial.validate_llm_copy(named("Gastón Benedetti"), BOTAFOGO)["headline"])

    def test_name_from_memory_is_rejected_even_when_not_listed(self):
        for extra in ({}, {"personas": []}):
            with self.assertRaisesRegex(ValueError, "unsourced_person"):
                editorial.validate_llm_copy({**named("Santiago Ascacibar"), **extra}, BOTAFOGO)

    def test_name_glued_in_the_link(self):
        item = {**BOTAFOGO, "source_url": "https://x.com.ar/botafogo-gastonbenedetti-refuerzo"}
        self.assertIn("Benedetti", editorial.validate_llm_copy(named("Gastón Benedetti"), item)["headline"])

    def test_more_real_hidden_posts(self):
        for headline, caption in (
                ("Argentinos Juniors presenta su primer refuerzo", "Argentinos Juniors confirmó un fichaje para 2027, según Olé Argentina."),
                ("Boca perdería a un jugador", "Un equipo de México lo quiere. Quedó atrás en la consideración de Arruabarrena."),
                ("Defensor de River se burla de delanteros por falta de goles", "El defensa de River bromeó con sus delanteros.")):
            self.assertTrue(named_people.hidden_protagonist({"headline": headline, "caption": caption}), headline)

    def test_stories_without_a_hidden_player_pass(self):
        for headline, caption in (
                ("River busca un delantero para la Copa Libertadores", "River busca un delantero."),
                ("Boca aguantó con un jugador menos en Rosario", "Boca empató con uno menos."),
                ("Manchester City evalúa un cambio de arquero", "El entrenador del City lo analiza."),
                ("El entrenador del City apunta contra su equipo", "El DT criticó al equipo."),
                ("Boca avanza por un lateral del Racing de Estrasburgo", "Boca negocia por Mateo Del Blanco, de 23 años."),
                ("River e Independiente definirán un finalista del Clausura", "Juegan el domingo.")):
            self.assertFalse(named_people.hidden_protagonist({"headline": headline, "caption": caption}), headline)

    def test_owner_text_is_trusted(self):
        self.assertFalse(named_people.hidden_protagonist({**HIDDEN, "text_before_owner_edit": {"headline": "x"}}))


class MeaningTests(unittest.TestCase):
    def test_proofreader_cannot_turn_the_news_around(self):
        self.assertTrue(copy_review.meaning_changed("Mourinho decide no vender a Vinicius", "Mourinho decide vender a Vinicius al Arsenal"))
        self.assertTrue(copy_review.meaning_changed("Mourinho decidió mantener a Vinicius", "Mourinho decidió vender a Vinicius"))
        self.assertTrue(copy_review.meaning_changed("El Arsenal ganó el clásico", "El Arsenal no ganó el clásico"))

    def test_proofreader_cannot_summarise(self):
        # Published on 29 Dec 2026 after "fixes" that threw away names and facts.
        self.assertTrue(copy_review._dropped("Konate deja Liverpool por Real Madrid. Ibrahima Konate jugó 183 partidos con Liverpool.",
                                             "Konate se va de Liverpool. Busca ser el mejor en Real Madrid."))
        self.assertTrue(copy_review._dropped("Gabby Agbonlahor cree que Arsenal venderá a Viktor Gyokeres.",
                                             "Agbonlahor cree que Arsenal venderá a Gyokeres."))
        self.assertFalse(copy_review._dropped("Boca avanza en fichaje de Mateo Del Blanco, de 23 años.",
                                              "Boca avanza en el fichaje de Mateo Del Blanco, de 23 años."))

    def test_summer_exit_is_not_news_in_december(self):
        konate = {"title": "Konate on Liverpool exit and wanting to become best in the world", "description": "",
                  "article_context": "Ibrahima Konate left Liverpool to join Real Madrid in the summer."}
        self.assertEqual(certainty_error({**konate, "headline": "Konate se va de Liverpool"}), "historical_transfer_as_current")
        self.assertEqual(certainty_error({**konate, "headline": "Konate explica por qué salió de Liverpool"}), "")

    def test_wording_fixes_are_allowed(self):
        self.assertFalse(copy_review.meaning_changed("Arsenal no vende a Lewis-Skelly", "Arsenal descarta vender a Lewis-Skelly en enero"))
        self.assertFalse(copy_review.meaning_changed("Boca avanza en fichaje de Del Blanco", "Boca avanza en el fichaje de Del Blanco"))

    def test_sale_the_source_denies(self):
        self.assertEqual(certainty_error({**VINICIUS, "headline": "Mourinho decide vender a Vinicius al Arsenal"}), "sale_against_source")
        self.assertEqual(certainty_error({**VINICIUS, "headline": "Mourinho decide no vender a Vinicius"}), "")
        willing = {**VINICIUS, "article_context": "Chelsea will not sell him, but it has emerged that they are willing to sell."}
        self.assertEqual(certainty_error({**willing, "headline": "Mourinho decide vender a Vinicius al Arsenal"}), "")


if __name__ == "__main__":
    unittest.main()

import unittest

import editorial
import free_llm
import named_people

CITY = dict(
    title='Un error en Manchester City podría darle hueco a un argentino: "No podemos seguir recibiendo goles"',
    description="El entrenador del City reconoció que analizará darle descanso al arquero italiano después de otro "
                "error que terminó en gol. La transmisión enfocó al argentino en el banco y la posibilidad de un "
                "cambio empieza a tomar fuerza.",
    source="Perfil Deportes", sport="FUTBOL")
CAPTION = ("El entrenador del City reconoció que analizará darle descanso al arquero italiano después de otro error "
           "que terminó en gol. La transmisión enfocó al argentino en el banco.")


class NamedPeopleTest(unittest.TestCase):
    def test_coach_filled_in_from_memory_is_rejected(self):
        """27/12/2026: published "Pep" while Enzo Maresca was the City coach."""
        copy = dict(headline="Pep analiza cambio de arquero en Manchester City", caption=CAPTION, personas=[])
        with self.assertRaisesRegex(ValueError, "unsourced_person"):
            editorial.validate_llm_copy(copy, CITY)

    def test_same_story_without_the_name_passes(self):
        copy = dict(headline="Manchester City analiza un cambio de arquero", caption=CAPTION, personas=[])
        self.assertEqual(editorial.validate_llm_copy(copy, CITY)["headline"], copy["headline"])

    def test_name_in_the_article_is_allowed(self):
        for text in ("Guardiola habló", "Pep habló"):
            for name in ("Pep", "Guardiola", "Pep Guardiola"):
                self.assertEqual(named_people.invented_person(name + " habló del City", "", text), "")

    def test_old_coach_in_caption(self):
        source = "Liverpool boss explains Van Dijk absence after Andoni Iraola opted against risking him"
        self.assertEqual(named_people.invented_person("Liverpool explica la ausencia de Van Dijk",
                                                      "La decisión fue de Jürgen Klopp.", source), "Klopp")
        self.assertEqual(named_people.invented_person("Iraola explica la ausencia de Van Dijk", "", source), "")

    def test_person_the_model_lists_but_the_source_does_not(self):
        self.assertEqual(named_people.invented_person("El arquero Pérez sale", "", "The keeper is out", ["Juan Pérez"]), "Pérez")

    def test_completing_or_expanding_a_sourced_name_is_allowed(self):
        self.assertEqual(named_people.invented_person("Lionel Messi vuelve", "", "Lionel returns"), "")
        self.assertEqual(named_people.invented_person("Mauricio Pochettino gana", "", "Poch seeks first win"), "")
        self.assertEqual(named_people.invented_person("Cristiano Ronaldo juega", "", "CR7 vuelve"), "")

    def test_ordinary_words_are_not_people(self):
        self.assertEqual(named_people.invented_person("El Vasco define el equipo de Boca", "La Roma ganó.", "Boca"), "")

    def test_finished_story_is_held_unless_the_owner_wrote_it(self):
        row = dict(CITY, headline="Pep analiza cambio de arquero en Manchester City", caption=CAPTION,
                   ai_generated_at="2026-12-27T11:45:17+00:00")
        self.assertEqual(named_people.error(row), "unsourced_person")
        self.assertEqual(named_people.error(dict(row, text_before_owner_edit={"headline": "x"})), "")
        self.assertEqual(named_people.error(dict(row, manual_requested=True)), "")

    def test_prompt_forbids_completing_names(self):
        self.assertIn("NO completes el nombre de memoria", editorial.ai_messages(CITY)[0]["content"])


if __name__ == "__main__":
    unittest.main()

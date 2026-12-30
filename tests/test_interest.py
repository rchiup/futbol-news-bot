import unittest

import editorial
import interest


def story(headline, title="", **extra):
    return {"headline": headline, "title": title or headline, "sport": "FUTBOL", **extra}


class InterestTests(unittest.TestCase):
    def reason(self, *args, **extra):
        return interest.error(story(*args, **extra))

    def test_other_sports_are_out_even_when_the_feed_says_football(self):
        self.assertEqual(self.reason(
            "Beau Greaves hace historia al clasificar a octavos del Mundial",
            "Beau Greaves, la reina de los dardos que a los 22 años hace historia"), "not_football")
        self.assertEqual(self.reason(
            "Boca, Ferro y Racing de Chivilcoy vencen en la Liga Nacional",
            source_url="https://www.ole.com.ar/basquet/ferro-boca-platense.html"), "not_football")
        self.assertEqual(self.reason("Colapinto cierra el viernes en Abu Dhabi", sport="F1"), "not_football")

    def test_a_football_figure_in_another_sport_stays(self):
        self.assertEqual(self.reason("Messi sorprende en la final de la NBA", sport="NBA"), "")

    def test_words_in_passing_do_not_turn_football_into_another_sport(self):
        self.assertEqual(self.reason("Cuti Romero marca en el póker de goles del Atlético de Madrid"), "")
        self.assertEqual(self.reason("Biscay arranca con cuatro piezas clave de River en Huracán",
                                     description="El técnico lanzó un dardo y habló del plantel de fútbol."), "")

    def test_unknown_players_need_more_than_a_big_club(self):
        for headline in ("Liverpool puede fichar a Yankuba Minteh", "Perry Groves critica a Arsenal",
                         "Phil Parkinson afirma que Wrexham trabaja en fichajes de enero",
                         "Belluschi dueño de bar en Río Cuarto"):
            self.assertEqual(self.reason(headline), "unknown_protagonist", headline)

    def test_stories_that_worked_stay(self):
        for headline in ("Evra le pide a Riquelme seis meses en Boca", "Martínez Quarta pensó en dejar el fútbol",
                         "Raphinha lidera la carrera por el Pichichi y amenaza récord de Messi",
                         "Batacazo de Liverpool: Barcelona pide 30 M por Balde",
                         "Gustavo Álvarez asume como DT de Independiente hasta 2027",
                         "Matías Catalán deja Talleres y se suma a Colo Colo",
                         "Manchester United enfrenta riesgo real de descenso"):
            self.assertEqual(self.reason(headline), "", headline)

    def test_the_summary_can_name_who_the_original_title_hides(self):
        hidden = {"title": "Liverpool star's contract talks hit deadlock", "sport": "FUTBOL",
                  "description": "Mohamed Salah has rejected the latest football offer."}
        self.assertEqual(interest.error(hidden), "")

    def test_results_and_owner_requests_are_not_filtered(self):
        self.assertEqual(self.reason("Everton 0-0 Manchester City", match_result={"home": "Everton"}), "")
        self.assertTrue(editorial.audience_allowed(story("Final de dardos", manual_requested=True)))


if __name__ == "__main__":
    unittest.main()

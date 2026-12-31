"""Post del 31 dic 2026: "Maguire no debió cobrar penal en Arsenal". Lo cobró el árbitro."""
import unittest
from pathlib import Path

import free_llm
import key_facts

SOURCE = ("Maguire penalty award at Arsenal was incorrect - panel. Harry Maguire won the spot-kick when he went to ground. "
          "Referee Jarred Gillett pointed to the spot. The second yellow card was wrong.")


class WrongRulingTests(unittest.TestCase):
    def test_published_mistakes_are_rejected(self):
        for headline, source in (
                ("Maguire no debió cobrar penal en Arsenal", SOURCE),
                ("Kai Havertz anula gol con polémica y Arsenal pierde punto", "Why Kai Havertz's controversial goal stood"),
                ("Jude Bellingham expulsa a Real Madrid tras perder 2-1 ante Alavés", "Jude Bellingham sent off for diving"),
                ("Juventus pierde tras expulsar a Randal Kolo Muani", "Kolo Muani sent off for slap as Juventus lose")):
            self.assertTrue(key_facts.wrong_ruling(headline, "", source), headline)
        self.assertEqual(key_facts.error({"title": SOURCE, "headline": "Maguire no debió cobrar penal en Arsenal", "caption": "El panel lo consideró incorrecto."}), "wrong_ruling")

    def test_caption_is_checked_too(self):
        self.assertTrue(key_facts.wrong_ruling("El penal a Maguire estuvo mal cobrado", "Fue ante Arsenal. Maguire cobró un penal inexistente.", SOURCE))

    def test_right_wording_passes(self):
        for headline in ("El penal a Maguire ante Arsenal estuvo mal cobrado", "Gillett no debió cobrar penal a Maguire",
                         "Jarred Gillett cobró un penal que no era", "El árbitro no debió cobrar penal a Maguire",
                         "A Maguire le cobraron un penal que no era", "Maguire ganó un penal que no era", "Arteta pide anular el penal a Maguire",
                         "Maguire dice que el árbitro debió cobrar penal", "Mings fue expulsado y Villa perdió 5-2", "Maguire cobró 10 millones"):
            self.assertFalse(key_facts.wrong_ruling(headline, "", SOURCE), headline)
        self.assertFalse(key_facts.wrong_ruling("Grimsby Town expulsa a un niño de 10 años", "", "Boy, 10, removed from stadium"))
        self.assertFalse(key_facts.wrong_ruling("Pereira cobró penal para Arsenal y se arrepintió", "", "El árbitro cobró penal. Gonzalo Pereira había sancionado una infracción."))

    def test_the_writer_gets_a_specific_hint(self):
        self.assertIn('"wrong_ruling"', Path(free_llm.__file__).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

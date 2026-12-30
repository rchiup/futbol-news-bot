"""Post del 30 dic 2026: "Messi predijo su Mundial 2011 mientras escapaba el hijo"."""
import unittest

import key_facts

SOURCE = ("La historia desconocida detrás del presagio de Messi sobre el Mundial que ganó. Se hizo viral un video de una nota de 2011. "
          "Aparece Agustín, el hijo de la periodista Verónica Brunati. Lionel Messi presagió que iba a ganar un Mundial en mayo de 2011, "
          "después de Alemania 2006 y Sudáfrica 2010.")


class WorldCupTests(unittest.TestCase):
    def test_messi_post_is_rejected(self):
        for copy in ("Messi predijo su Mundial 2011", "Messi soñó con el Mundial de 2011", "Messi y la Copa del Mundo 2011"):
            self.assertTrue(key_facts.invented_world_cup(copy, SOURCE), copy)
        item = {"title": SOURCE, "headline": "Messi predijo en 2011 el Mundial que ganó mientras su hijo escapaba", "caption": "Messi lo dijo en 2011."}
        self.assertEqual(key_facts.error(item), "wrong_parent")
        self.assertEqual(key_facts.error({**item, "headline": "Messi predijo su Mundial 2011"}), "invented_world_cup")

    def test_real_world_cups_pass(self):
        for copy, source in (
                ("Messi quedó afuera del Mundial 2010", SOURCE),
                ("Messi predijo en 2011 que ganaría un Mundial", SOURCE),
                ("Francia ganó el Mundial 2018", "Francia fue campeón en Rusia 2018."),
                ("Argentina mira al Mundial de 2027", "Argentina se prepara para el Mundial Femenino 2027 en Brasil."),
                ("Alemania ganó el Mundial 2011", "Germany hosted the 2011 Women's World Cup."),
                ("Boca jugó el Mundial de Clubes 2025", "Boca disputó el Mundial de Clubes 2025.")):
            self.assertFalse(key_facts.invented_world_cup(copy, source), copy)

    def test_year_of_another_world_cup_needs_the_source(self):
        self.assertTrue(key_facts.invented_world_cup("Argentina ganó el Mundial 1986", "Argentina celebró un título histórico."))


class ParentTests(unittest.TestCase):
    def test_child_given_to_the_wrong_person(self):
        self.assertTrue(key_facts.wrong_parent("El hijo de Lionel Messi se escapó del cochecito", "", SOURCE))
        self.assertTrue(key_facts.wrong_parent("Messi predijo el Mundial mientras escapaba el hijo", "", SOURCE))
        self.assertTrue(key_facts.wrong_parent("Cruz, hijo de Roger Federer, jugará en Australia", "", "Cruz Hewitt, son of Lleyton Hewitt, gets wild card"))

    def test_right_parent_or_unknown_passes(self):
        self.assertFalse(key_facts.wrong_parent("El hijo de Verónica Brunati se cruzó en una nota a Messi", "", SOURCE))
        self.assertFalse(key_facts.wrong_parent("Messi predijo que ganaría un Mundial", "Detrás aparece Agustín, hijo de la periodista Verónica Brunati.", SOURCE))
        self.assertFalse(key_facts.wrong_parent("Cruz, hijo de Lleyton Hewitt, jugará en Australia", "", "Cruz Hewitt, son of Lleyton, gets wild card"))
        self.assertFalse(key_facts.wrong_parent("LeBron James supera a su hijo Bronny", "", "LeBron and Bronny James become first father and son"))


if __name__ == "__main__":
    unittest.main()

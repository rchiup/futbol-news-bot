import unittest
from quality_gate import copy_error


class SubjectTest(unittest.TestCase):
    def setUp(self):
        self.row = dict(title="Pasillo del campeón: cómo nació uno de los gestos más memorables",
                        description="La vieja costumbre nació en Argentina y se expandió por todo el planeta.",
                        headline="El pasillo del campeón nació en Argentina",
                        caption="La tradición se extendió a otras canchas del mundo.")

    def test_valid(self):
        self.assertEqual(copy_error(self.row), "")

    def test_broken(self):
        self.assertEqual(copy_error(dict(self.row, headline="Albiceleste gestó campeón y se volvió mundial")), "broken_champion_phrase")

    def test_missing(self):
        self.assertEqual(copy_error(dict(self.row, headline="Este gesto argentino se volvió mundial")), "missing_named_subject")

    def test_unsupported_year(self):
        row = dict(self.row, caption="Se popularizó en la Copa América 2021.")
        self.assertEqual(copy_error(row), "unsourced_year")
        self.assertEqual(copy_error(dict(row, article_context=row["caption"])), "")

    def test_unsupported_cup(self):
        row = dict(self.row, caption="Se popularizó en la Copa América.")
        self.assertEqual(copy_error(row), "unsourced_tournament")

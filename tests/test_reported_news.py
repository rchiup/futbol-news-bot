import unittest
from quality_gate import certainty_error
from platform_strategy import hot_hook


class ReportedNews(unittest.TestCase):
    def test_indirect_claim_requires_attribution(self):
        row = dict(description="He has no desire to stay, according to reports.",
                   headline="Haaland rechaza jugar en Championship si el City desciende")
        self.assertEqual(certainty_error(row), "reported_decision_as_fact")
        self.assertFalse(certainty_error(dict(row, headline="Según la prensa, " + row["headline"])))

    def test_club_questions_match_the_story(self):
        self.assertIn("partido", hot_hook(dict(headline="Día Mundial del Hincha de Boca")))
        self.assertIn("titular", hot_hook(dict(headline="Hinchas de River eligen equipo ideal")))
        self.assertEqual(hot_hook(dict(headline="Hinchas de River denuncian violencia")), "")

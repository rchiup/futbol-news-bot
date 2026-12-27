from datetime import datetime, timezone
import unittest
from unittest.mock import patch

import editorial
import social_learning as learn

NOW = datetime(2026, 12, 27, 15, tzinfo=timezone.utc)
EVRA = {"headline": "Evra le pide a Riquelme seis meses en Boca"}
OTHER = {"headline": "Boca prepara su regreso a los entrenamientos"}


class RequestTest(unittest.TestCase):
    def test_ranking(self):
        with patch.object(learn, "preferences", return_value={}):
            self.assertIs(editorial.publishing_order([OTHER, EVRA], NOW, ("youtube",))[0], EVRA)
        for network, mode in [("instagram", "core"), ("youtube", "variation"), ("youtube", "experiment")]:
            self.assertEqual(learn.boost(EVRA, network, {}, mode), learn.boost(OTHER, network, {}, mode))
        self.assertEqual(learn.boost(EVRA, "youtube", {"boca_river": -1}, "core"), -1)
        self.assertTrue(learn.concrete_request({"headline":"Vidal pidió dos años en River"}))
        for title in ["Evra le pide algo a Boca", "Boca ganó seis partidos", "¿Evra pide seis meses en Boca?"]:
            self.assertFalse(learn.concrete_request({"headline": title}))

    def test_weekly(self):
        data = {}
        for i in range(24):
            learn.remember(data, "youtube", i, EVRA if i < 12 else OTHER,
                           {"views": 200 if i < 12 else 1000}, NOW, 51)
        model = learn.weekly(data, NOW, {})["youtube"]
        self.assertEqual(model["weights"]["concrete_request"], -1)
        self.assertLess(learn.boost(EVRA, "youtube", model["weights"], "core"),
                        learn.boost(OTHER, "youtube", model["weights"], "core"))

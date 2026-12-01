import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import growth_metrics as gm

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)


class FakeResp:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        return self.body


class FakeGraph:
    def __init__(self):
        self.calls = []

    def get(self, url, params, headers, timeout):
        self.calls.append((url, params))
        assert "Bearer" in headers["Authorization"]
        if url.endswith("/insights"):
            return FakeResp({"data": [{"name": "views", "values": [{"value": 120}]},
                                      {"name": "reach", "total_value": {"value": 90}},
                                      {"name": "shares", "values": [{"value": 3}]}]})
        return FakeResp({"username": "chaofelicevich", "followers_count": 41})


class GrowthMetricsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "metrics.json"
        self.env = {"IG_ACCESS_TOKEN": "secret-token", "IG_USER_ID": "123"}

    def queue(self):
        return [{"id": "a", "instagram_media_id": "m1", "posted_at": (NOW - timedelta(hours=7)).isoformat(),
                 "publish_format": "reel", "headline": "Alexis Sánchez vuelve a la Roja"},
                {"id": "b", "instagram_media_id": "m2", "posted_at": (NOW - timedelta(minutes=20)).isoformat()},
                {"id": "c", "instagram_media_id": "m3", "posted_at": (NOW - timedelta(days=6)).isoformat()}]

    def test_checkpoints_and_missing_metrics_are_none_not_zero(self):
        graph = FakeGraph()
        data = gm.collect(self.queue(), session=graph, now=NOW, env=self.env, path=self.path)
        cps = data["media"]["m1"]["checkpoints"]
        self.assertEqual(set(cps), {"1h", "6h"})
        self.assertEqual(cps["1h"]["status"], "missed")  # never back-filled with a 7h reading
        self.assertEqual(cps["6h"]["views"], 120)
        self.assertEqual(cps["6h"]["reach"], 90)
        self.assertIsNone(cps["6h"]["saved"])
        self.assertNotIn("m2", data["media"])  # younger than 1h
        self.assertNotIn("m3", data["media"])  # older than 96h
        self.assertEqual(data["followers"][-1]["instagram"], 41)
        self.assertNotIn("secret-token", self.path.read_text())

    def test_no_duplicate_calls_for_captured_checkpoints(self):
        graph = FakeGraph()
        gm.collect(self.queue(), session=graph, now=NOW, env=self.env, path=self.path)
        graph2 = FakeGraph()
        gm.collect(self.queue(), session=graph2, now=NOW + timedelta(minutes=15), env=self.env, path=self.path)
        self.assertEqual(graph2.calls, [])

    def test_strategy_change_requires_sample(self):
        small = {"reel": {"n": 5, "reach_median": 900, "conclusive": False},
                 "image": {"n": 5, "reach_median": 100, "conclusive": False}}
        self.assertIsNone(gm.suggest_reel_share(small))
        big = {"reel": {"n": 30, "reach_median": 300, "conclusive": True},
               "image": {"n": 25, "reach_median": 100, "conclusive": True}}
        self.assertEqual(gm.suggest_reel_share(big), 0.85)
        worse = {"reel": {"n": 30, "reach_median": 50, "conclusive": True},
                 "image": {"n": 25, "reach_median": 100, "conclusive": True}}
        self.assertEqual(gm.suggest_reel_share(worse), 0.75)

    def test_features_detect_chilean_angle(self):
        self.assertEqual(gm.features(self.queue()[0])["chile"], "chile")


if __name__ == "__main__":
    unittest.main()

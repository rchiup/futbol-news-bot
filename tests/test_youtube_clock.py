import unittest
from datetime import datetime, timedelta, timezone

import social_learning
import youtube_clock as clock

NOW = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)  # 09:00 in Chile


def video(posted, views, topic="otros"):
    return {"platform": "youtube", "topic": topic, "section": "Actualidad", "views": views,
            "age_h": 50, "at": (posted + timedelta(hours=50)).isoformat()}


def sample(night=200, day=5, days=20, topic=lambda i, hour: "otros"):
    start = datetime(2026, 12, 7, 3, tzinfo=timezone.utc)  # 00:00 in Chile
    return [video(start + timedelta(days=i, hours=h), night if h < 12 else day, topic(i, h))
            for i in range(days) for h in (1, 5, 9, 13, 17)]


def sent(*moments):
    return [{"id": str(i), "youtube_attempt_at": m.isoformat()} for i, m in enumerate(moments)]


class YouTubeClockTests(unittest.TestCase):
    def test_learns_strong_hours_and_ignores_flat_ones(self):
        model = clock.clock(sample())
        self.assertTrue(model["active"])
        self.assertIn(4, model["strong"])
        self.assertNotIn(16, model["strong"])
        self.assertFalse(clock.clock(sample(night=50, day=50))["active"])
        self.assertFalse(clock.clock(sample(days=5))["active"])

    def test_one_viral_video_does_not_make_an_hour_strong(self):
        rows = sample()
        rows.append(video(datetime(2026, 12, 20, 20, tzinfo=timezone.utc), 30000))
        self.assertNotIn(16, clock.clock(rows)["strong"])

    def test_inactive_model_keeps_the_fixed_gap(self):
        self.assertFalse(clock.due(sent(NOW - timedelta(hours=3)), NOW, {"active": False}))
        self.assertTrue(clock.due(sent(NOW - timedelta(hours=5)), NOW, {"active": False}))

    def test_paces_by_hour_with_a_daily_cap(self):
        model = {"active": True, "strong": [0, 2, 4, 6, 8, 22]}
        self.assertTrue(clock.due(sent(NOW - timedelta(hours=3)), NOW, model))
        self.assertFalse(clock.due(sent(NOW - timedelta(hours=2)), NOW, model))
        full = sent(*(NOW - timedelta(hours=3 * i) for i in range(1, 7)))
        self.assertFalse(clock.due(full, NOW, model))

    def test_each_weak_block_gets_a_turn_and_only_one_per_day(self):
        model = {"active": True, "strong": [0, 2, 4, 6, 8, 22]}
        turns = set()
        for day in range(6):
            opened = [h for h in range(10, 22, 2) if clock.due(
                [], datetime(2026, 12, 30, h + 3, 30, tzinfo=timezone.utc) + timedelta(days=day), model)]
            self.assertEqual(len(opened), 1)
            turns.update(opened)
        self.assertEqual(turns, {10, 12, 14, 16, 18, 20})

    def test_topics_are_compared_without_the_hour_effect(self):
        # Same reach at the same hour; Boca simply gets four of every five night slots.
        rows = sample(topic=lambda i, hour: "boca_river" if (i % 5 > 0) == (hour < 12) else "europa")
        raw = {k: social_learning.summarize([r for r in rows if r["topic"] == k]) for k in ("boca_river", "europa")}
        self.assertEqual(social_learning.compare(raw["boca_river"], raw["europa"]), 1)
        data = {"observations": {str(i): r for i, r in enumerate(rows)}}
        weights = social_learning.weekly(data, NOW, {})["youtube"]["weights"]
        self.assertEqual(weights.get("boca_river", 0), 0)

    def test_a_better_topic_still_wins_at_the_same_hour(self):
        rows = sample(topic=lambda i, hour: "boca_river" if i % 2 else "europa")
        for r in rows:
            r["views"] *= 4 if r["topic"] == "boca_river" else 1
        data = {"observations": {str(i): r for i, r in enumerate(rows)}}
        self.assertEqual(social_learning.weekly(data, NOW, {})["youtube"]["weights"]["boca_river"], 1)


if __name__ == "__main__":
    unittest.main()

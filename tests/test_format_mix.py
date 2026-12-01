import unittest
from datetime import datetime, timedelta, timezone

import format_mix

REF = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
ENV = {"ENABLE_REELS": "true", "REEL_TARGET_SHARE": "0.8", "REEL_MIN_GAP_MINUTES": "8"}


def posted(kind, minutes_ago, i):
    at = (REF - timedelta(minutes=minutes_ago)).isoformat()
    return {"id": f"p{i}", "publish_format": kind, "instagram_media_id": f"m{i}",
            "posted_at": at, "format_attempt_at": at}


class FormatMixTests(unittest.TestCase):
    story = {"headline": "Paulo Díaz analiza su presente en River Plate", "caption": "x"}

    def test_scoreboards_stay_static(self):
        fmt, why = format_mix.choose({**self.story, "match_result": [{}, {}]}, [], REF, 4, env=ENV)
        self.assertEqual((fmt, why), ("image", "static_story"))
        fmt, _ = format_mix.choose({"headline": "Así quedó la tabla de posiciones del Campeonato"}, [], REF, 4, env=ENV)
        self.assertEqual(fmt, "image")

    def test_reel_when_below_target_share(self):
        # Production state on 2026-12-01: ~14% reels.
        queue = [posted("image", 30 + i * 20, i) for i in range(6)] + [posted("reel", 300, 99)]
        fmt, why = format_mix.choose(self.story, queue, REF, 3, env=ENV)
        self.assertEqual(fmt, "reel")
        self.assertTrue(why.startswith("below_target"))

    def test_image_when_reels_already_above_target_and_not_priority(self):
        queue = [posted("reel", 20 + i * 20, i) for i in range(9)] + [posted("image", 400, 50)]
        self.assertEqual(format_mix.choose(self.story, queue, REF, 3, env=ENV)[0], "image")

    def test_priority_story_is_reel_even_above_target(self):
        queue = [posted("reel", 20 + i * 20, i) for i in range(9)]
        hot = {"headline": "Polémica por el VAR en el clásico Colo-Colo y la U"}
        self.assertEqual(format_mix.choose(hot, queue, REF, 3, env=ENV), ("reel", "video_priority"))

    def test_min_gap_between_reels(self):
        queue = [posted("reel", 3, 1)]
        self.assertEqual(format_mix.choose(self.story, queue, REF, 3, env=ENV)[0], "image")
        hot = {"headline": "Real Madrid confirma la lesión de Mbappé"}
        self.assertEqual(format_mix.choose(hot, queue, REF, 3, env=ENV)[0], "wait")

    def test_needs_two_narration_beats_and_flag(self):
        self.assertEqual(format_mix.choose(self.story, [], REF, 1, env=ENV)[0], "image")
        self.assertEqual(format_mix.choose(self.story, [], REF, 3, env={})[0], "image")

    def test_unconfirmed_posts_do_not_count_toward_share(self):
        queue = [{"publish_format": "reel", "posted_at": REF.isoformat()}]
        self.assertEqual(format_mix.rolling_mix(queue, REF), (0, 0))


if __name__ == "__main__":
    unittest.main()

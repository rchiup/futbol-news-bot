from datetime import datetime, timezone
import unittest
import editorial
import reels
import platform_strategy as strategy
import retention
import social_learning as learning
import growth_metrics


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(id="test", headline="Polémica con el VAR",
                        caption="El árbitro anuló el gol. El VAR revisó la jugada en el último minuto.")
        self.now = datetime.now(timezone.utc)

    def test_question_comes_after_the_promise(self):
        hook = strategy.hot_hook(self.row)
        for style in ("youtube", "tiktok"):
            cut = dict(self.row, video_style=style)
            if style == "tiktok":
                cut["short_script"] = strategy.tiktok_script(cut)
                self.assertTrue(cut["short_script"])
            text = " ".join(reels.narration(cut))
            first = text.split(hook)[0].strip()
            self.assertTrue(first)
            self.assertIn(first, self.row["headline"] + ". " + self.row["caption"])
            self.assertEqual(text.count(hook), 1)
            for fact in strategy.facts(self.row):
                self.assertIn(fact, text)
            self.assertTrue(text.endswith("último minuto."))

    def test_sensitive_and_rumor(self):
        text = "El jugador sufrió una lesión. El árbitro detuvo el partido."
        self.assertEqual(retention.script(self.row, text), text)
        text = "El delantero podría salir. El acuerdo aún no se confirma."
        self.assertIn(text, retention.script(dict(self.row, headline="Posible fichaje del delantero"), text))

    def test_separate_assets(self):
        cut = dict(self.row, video_style="instagram", ig_audio="music")
        signatures = {editorial.video_signature(cut),
                      editorial.video_signature(dict(cut, ig_audio="voice")),
                      editorial.video_signature(dict(cut, video_style="youtube"))}
        self.assertEqual(len(signatures), 3)

    def test_retention(self):
        data = {}
        for i in range(40):
            self.assertEqual(learning.audio_trial(data,self.now)["voice_percent"], 50)
            arm = "voice" if i % 2 else "music"
            row = dict(self.row, ig_audio=arm, ig_duration=10, publish_format="reel")
            snap = {"views": 20, "ig_reels_avg_watch_time": 6000 if i % 2 else 2500}
            learning.remember(data, "instagram", str(i), row, snap, self.now, 49)
        trial = learning.audio_trial(data, self.now)
        self.assertEqual(trial["voice_percent"], 80)
        self.assertEqual(trial["median_fraction"]["music"], .25)

    def test_missing_metric(self):
        snap, _ = growth_metrics.parse_media_insights({"ok": True,"data":{"data":[]}})
        self.assertIsNone(snap["ig_reels_avg_watch_time"])

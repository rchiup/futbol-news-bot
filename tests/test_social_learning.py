from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch, Mock
import tempfile

import editorial
import football_features
import growth_metrics
import platform_strategy
import social_learning as learn

NOW = datetime(2026,12,24,14,tzinfo=timezone.utc)


class Learning(unittest.TestCase):
    def test_mature_unique(self):
        data = {}
        for age in (47, 72, 50, 52):
            learn.remember(data, "instagram", 5, {"headline":"Boca gana"}, {"views":age}, NOW, age)
        self.assertEqual(data["observations"]["instagram:5"]["views"], 50)
        self.assertEqual(data["observations"]["instagram:5"]["topic"], "boca_river")
        self.assertEqual(learn.weekly(data, NOW+timedelta(days=40), {})["instagram"]["n"], 0)

    def test_separate_networks_and_week(self):
        rows = {str(i):dict(platform="tiktok", topic="messi" if i<12 else "otros",
                    views=50, completion=.7 if i<12 else .15, age_h=60, at=NOW.isoformat()) for i in range(24)}
        self.assertFalse(learn.weekly({}, NOW, dict(list(rows.items())[1:]))["tiktok"]["weights"])
        data = {}
        model = learn.weekly(data, NOW, rows)
        self.assertEqual(model["tiktok"]["weights"], {"messi":1})
        self.assertFalse(model["youtube"]["weights"])
        self.assertEqual(learn.weekly(data, NOW+timedelta(hours=1), {})["tiktok"]["n"], 24)
        self.assertEqual(learn.weekly(data, NOW+timedelta(days=7), {})["tiktok"]["n"], 0)
        self.assertFalse(learn.weekly({}, NOW, {"a":None,"b":{},"c":"bad"})["threads"]["n"])

    def test_reel_cap(self):
        data = {}
        for i in range(40):
            learn.remember(data, "instagram", i, {"publish_format":"reel" if i<20 else "image"},
                           {"views":50 if i<20 else 100}, NOW, 49)
        self.assertEqual(learn.weekly(data,NOW,{})["instagram"]["reel_cap"],7)

    def test_assignment(self):
        modes = [learn.lane(i) for i in range(10)]
        self.assertEqual([modes.count(k) for k in ("core","variation","experiment")],[7,2,1])
        self.assertEqual(learn.boost({"headline":"River gana"}, "youtube", {}, "core"),1)
        self.assertEqual(learn.boost({"headline":"River gana"}, "youtube", {"boca_river":-1}, "core"),-1)
        with patch.object(learn,"preferences",return_value={"messi":1}):
            rows = [{"headline":"Liverpool gana"},{"headline":"Messi gana"}]
            self.assertIs(editorial.publishing_order(rows,NOW,("tiktok",))[0],rows[1])

    def test_explainer(self):
        row = dict(id="example", headline="Boca negocia el fichaje de un delantero",
                   caption="Boca negocia con el delantero. El club todavía no presentó una oferta formal.")
        self.assertEqual(learn.section(row),"Mercado de pases")
        self.assertEqual(platform_strategy.tiktok_script(row),row["caption"])
        self.assertEqual(len(football_features.panels(row)),2)
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(len(football_features.slides(row,folder,"CHAO FELICEVICH")),2)
        self.assertFalse(football_features.panels(dict(row,caption="El jugador sufrió una lesión. El club todavía no emitió un parte médico.")))

    @patch("growth_metrics.youtube_direct.configured", return_value=True)
    @patch("growth_metrics.youtube_direct.access_token",return_value="test")
    @patch("growth_metrics.delivery_state.platform_state",return_value="published")
    @patch("growth_metrics.delivery_state.public_url",return_value="https://youtu.be/abcdefghijk")
    def test_actual_youtube_time(self,*args):
        session=Mock()
        session.get.return_value.json.return_value={"items":[{"id":"abcdefghijk","statistics":{"viewCount":"200"},
                "snippet":{"publishedAt":(NOW-timedelta(hours=51)).isoformat()}}]}
        data={}
        growth_metrics.collect_shorts([{"id":"story","headline":"Messi gana"}],data,NOW,session)
        self.assertEqual(data["observations"]["youtube:abcdefghijk"]["views"],200)

    def test_roundup_requires_two_recent_published_stories(self):
        local = NOW.astimezone(learn.CL).replace(hour=20)
        row = dict(headline="Boca negocia el fichaje de un delantero",
                   caption="Boca negocia con el delantero. El club todavía no presentó una oferta formal.")
        history = [dict(headline=title, posted_at=local.isoformat(), published_at=local.isoformat(),
                        instagram_media_id=str(i)) for i,title in enumerate([
                        "Arsenal confirmó el fichaje de su lateral",
                        "River recibió una oferta por su arquero"])]
        self.assertFalse(football_features.market_roundup(row, history[:1], local))
        self.assertEqual(len(football_features.market_roundup(row, history, local)),2)
        history[0]["market_digest"] = [["15:00","Nota"]]
        self.assertFalse(football_features.market_roundup(row, history, local))

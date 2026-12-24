import unittest
from datetime import datetime,timedelta,timezone
import social_learning as learn
import platform_strategy as strategy
from growth import append_promotion


class Engine(unittest.TestCase):
    def test_profiles(self):
        row=dict(headline="Boca negocia el fichaje de Messi",caption="Boca inició conversaciones con Messi. El jugador todavía no respondió.")
        for p in learn.NETWORKS:
            self.assertIn("BocaJuniors",strategy.search_tags(row,p))
        for body in [append_promotion(row["caption"],row),strategy.discussion_text(row,row["caption"]),
                     strategy.social_text(row),strategy.social_text(row,True),
                     *(strategy.crosspost_caption(row,row["caption"],p) for p in ("tiktok","youtube"))]:
            self.assertIn("#BocaJuniors",body)
        plan=strategy.search_plan([dict(row,instagram_media_id="1")],{})
        self.assertFalse(plan["enabled"])
        self.assertEqual(plan["budget_clp"],0)
        self.assertTrue(plan["candidates"]["instagram"])
        self.assertFalse(plan["candidates"]["twitter"])
        self.assertTrue(strategy.search_plan([dict(row,buffer_twitter_status="sent")],{})["candidates"]["twitter"])

    def test_holdout_and_isolation(self):
        start=datetime(2026,10,1,tzinfo=timezone.utc)
        rows=[dict(at=(start+timedelta(hours=i)).isoformat(),topic="otros",views=100,
                   opening="cifra" if i%2 else "declarativo",completion=.9 if i%2 else .05)
              for i in range(120)]
        self.assertFalse(learn.fit_network(rows,"instagram")["active"])
        model=learn.fit_network(rows,"tiktok")
        self.assertTrue(model["active"])
        self.assertGreater(learn.prediction({"headline":"Boca ganó 2-1"},model["coefficients"]),0)
        for r in rows[-24:]:
            r["completion"]=1-r["completion"]
        self.assertFalse(learn.fit_network(rows,"tiktok")["active"])

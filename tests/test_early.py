import unittest
from datetime import datetime,timedelta,timezone
from early_views import evaluate
from social_benchmark import benchmark

class Early(unittest.TestCase):
    def test_no_cold_start_prediction(self):
        self.assertFalse(benchmark([], "instagram")["active"])
        self.assertFalse(evaluate({},datetime.now(timezone.utc))["active"])

    def test_early_beats_baselines(self):
        now=datetime.now(timezone.utc)
        data={"media":{}}
        for i in range(200):
            at=now-timedelta(hours=240-i)
            data["media"][str(i)]={"checkpoints":{
                "1h":dict(at=at.isoformat(),age_h=1,views=i%10),
                "24h":dict(at=(at+timedelta(hours=23)).isoformat(),age_h=24,views=2*(i%10)+1)}}
        self.assertTrue(evaluate(data,now)["active"])
        for r in data["media"].values():
            r["checkpoints"]["24h"]["views"]=r["checkpoints"]["1h"]["views"]
        self.assertFalse(evaluate(data,now)["active"])

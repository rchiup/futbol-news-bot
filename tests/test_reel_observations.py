from test_growth_metrics import FakeGraph, FakeResp, NOW
import growth_metrics as gm
import unittest, tempfile
from datetime import timedelta
from pathlib import Path


class Partial(FakeGraph):
    def get(self,url,params,headers,timeout):
        if "metric" in params:
            assert "follows" not in params["metric"]
            if "saved" in params["metric"]:
                return FakeResp({"error":{"code":100}},400)
            return FakeResp({"data":[{"name":"views","values":[{"value":20}]}]})
        return super().get(url,params,headers,timeout)


class ReelMetrics(unittest.TestCase):
    def test_retry_and_age(self):
        q = [dict(id="a",instagram_media_id="123",posted_at=(NOW-timedelta(hours=25)).isoformat(),
                  publish_format="reel",headline="Boca ganó 2 partidos")]
        with tempfile.TemporaryDirectory() as t:
            path = Path(t)/"m.json"
            data = gm.collect(q,Partial(),NOW,{"IG_ACCESS_TOKEN":"test","IG_USER_ID":"1"},path)
            report = gm.report(q,data)
            self.assertEqual(report["groups"]["team"]["Boca"]["views_median"],20)
            self.assertIsNone(report["groups"]["format"]["reel"]["shares_total"])
            snap = data["media"]["123"]["checkpoints"]["24h"]
            snap.update(status="denied",views=None)
            gm.save(data,path)
            data = gm.collect(q,Partial(),NOW,{"IG_ACCESS_TOKEN":"test","IG_USER_ID":"1"},path)
            self.assertEqual(data["media"]["123"]["recovery"]["views"],20)
            self.assertEqual(gm.report(q,data)["posts_with_metrics"],0)

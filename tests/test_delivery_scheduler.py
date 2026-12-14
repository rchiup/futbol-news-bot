import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
import delivery_scheduler as d
import buffer_publish as b
class DeliveryTests(unittest.TestCase):
    def test_independent_clock(self):
        now=datetime.now(timezone.utc)
        q=[{"youtube_attempt_at":now.isoformat()}]
        self.assertFalse(d.due(q,"youtube",now))
        self.assertTrue(d.due(q,"tiktok",now))
        self.assertTrue(d.due(q,"youtube",now+timedelta(minutes=16)))
    def test_avoid_duplicate(self):
        self.assertFalse(d.pending_platform({"zernio_youtube_status":"check_required"},"youtube"))
        self.assertTrue(d.pending_platform({"zernio_youtube_status":"sent"},"tiktok"))
    def test_quota(self):
        with patch.object(b,"configured",return_value=True),patch.dict("os.environ",{"BUFFER_YOUTUBE_CHANNEL_ID":"channel"}),patch.object(b,"graphql",return_value={"dailyPostingLimits":[{"channelId":"channel","isAtLimit":True}]}):
            self.assertFalse(b.network_has_capacity("youtube"))
    def test_refresh(self):
        item={"buffer_youtube_id":"post","buffer_youtube_status":"sending"}
        with patch.object(b,"configured",return_value=True),patch.object(b,"graphql",return_value={"post":{"id":"post","status":"sent","externalLink":"https://www.youtube.com/shorts/abc"}}):
            b.refresh(item,"youtube")
        self.assertEqual(item["buffer_youtube_status"],"sent")
        self.assertTrue(item["buffer_youtube_url"].endswith("abc"))
    def test_errors(self):
        self.assertEqual(b.classify_error("The daily posting limit for this channel has been reached!"),"daily_limit")

    def test_old_posts_do_not_drain_shared_quota(self):
        now=datetime.now(timezone.utc)
        rows=[{"buffer_twitter_id":str(i),"twitter_attempt_at":(now-timedelta(hours=h)).isoformat()}
              for i,h in enumerate([500,9,1])]
        rows[1]["buffer_twitter_checked_at"]=(now-timedelta(hours=2)).isoformat()
        self.assertEqual(d.verification_due(rows,now,lambda _:True),[(rows[2],"buffer","twitter")])
        self.assertFalse(d.pending_platform(rows[0],"twitter"))

    def test_tiktok_api_limit(self):
        now = datetime.now(timezone.utc)
        reason = b.classify_error("TikTok has detected a large number of posts published through the API for this channel.")
        self.assertEqual(reason, "daily_limit")
        rows = [{"tiktok_attempt_at":now.isoformat(), "buffer_tiktok_error":reason}]
        self.assertFalse(d.tiktok_due(rows, now + timedelta(hours=23)))
        self.assertTrue(d.tiktok_due(rows, now + timedelta(hours=25)))
        self.assertTrue(d.due(rows, "youtube", now))

    def test_tiktok_limit_survives_attempt_expiry(self):
        release = d.timestamp("2026-12-14T14:56:00Z")
        row = {"tiktok_attempt_at":"2026-12-13T14:53:00Z",
               "buffer_tiktok_id":"6b1eb18dcc218f1d97af5265"}
        self.assertFalse(d.tiktok_due([row], release - timedelta(seconds=1)))
        self.assertTrue(d.tiktok_due([row], release))
        row = {"tiktok_attempt_at":"2026-12-13T14:53:00Z",
               "zernio_tiktok_error":"daily_limit"}
        self.assertFalse(d.tiktok_due([row], release))
        self.assertTrue(d.tiktok_due([row], release + timedelta(minutes=2)))
        row["zernio_tiktok_checked_at"] = "2026-12-13T15:56:00Z"
        self.assertFalse(d.tiktok_due([row], release + timedelta(minutes=59)))
        self.assertTrue(d.tiktok_due([row], release + timedelta(hours=1)))

    def test_explicit_youtube_rejection(self):
        row = {"headline":"Boca gana"}
        with patch.object(b,"configured",return_value=True), patch.dict("os.environ",{"BUFFER_YOUTUBE_CHANNEL_ID":"channel"}), patch.object(b.cooldown,"available",return_value=True), patch.object(b,"graphql",return_value={"createPost":{"message":"daily posting limit"}}):
            b.buffer_youtube(row,"https://example.org/video.mp4","Boca gana")
        self.assertEqual(row["buffer_youtube_status"],"rejected")
        self.assertEqual(row["buffer_youtube_error"],"daily_limit")

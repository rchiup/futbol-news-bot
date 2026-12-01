import unittest

import delivery_state as ds


class DeliveryStateTests(unittest.TestCase):
    def test_intermediary_ack_is_not_published(self):
        row = {"buffer_tiktok_status": "sent"}  # no URL from the platform
        self.assertEqual(ds.platform_state(row, "tiktok"), "verify_pending")
        row["buffer_tiktok_url"] = "https://www.tiktok.com/@chaofelicevich/video/1"
        self.assertEqual(ds.platform_state(row, "tiktok"), "published")

    def test_quota_is_distinct_from_rejection(self):
        self.assertEqual(ds.platform_state({"buffer_youtube_status": "error", "buffer_youtube_error": "daily_limit"}, "youtube"), "quota_exhausted")
        self.assertEqual(ds.platform_state({"buffer_youtube_status": "error", "buffer_youtube_error": "provider_failure"}, "youtube"), "rejected")

    def test_check_required_and_unknown_are_verify_pending(self):
        self.assertEqual(ds.platform_state({"zernio_youtube_status": "check_required"}, "youtube"), "verify_pending")
        self.assertEqual(ds.platform_state({"zernio_youtube_status": "weird"}, "youtube"), "verify_pending")

    def test_best_provider_outcome_wins_once_per_platform(self):
        row = {"buffer_youtube_status": "error", "zernio_youtube_status": "published",
               "zernio_youtube_url": "https://youtube.com/shorts/x"}
        self.assertEqual(ds.platform_state(row, "youtube"), "published")
        self.assertEqual(ds.summarize([row])["youtube"], {"published": 1})

    def test_platforms_are_independent(self):
        row = {"status": "publish_error", "zernio_tiktok_status": "published", "zernio_tiktok_url": "u"}
        self.assertEqual(ds.platform_state(row, "instagram"), "rejected")
        self.assertEqual(ds.platform_state(row, "tiktok"), "published")
        self.assertEqual(ds.platform_state(row, "youtube"), "not_attempted")

    def test_instagram_requires_media_id(self):
        self.assertEqual(ds.platform_state({"status": "published"}, "instagram"), "not_attempted")
        self.assertEqual(ds.platform_state({"status": "published", "instagram_media_id": "1"}, "instagram"), "published")


    def test_direct_youtube_needs_public_status_not_just_an_id(self):
        row = {"direct_youtube_status": "processing", "direct_youtube_url": "https://www.youtube.com/watch?v=x"}
        self.assertEqual(ds.platform_state(row, "youtube"), "processing")
        row["direct_youtube_status"] = "private"
        self.assertEqual(ds.platform_state(row, "youtube"), "verify_pending")
        row["direct_youtube_status"] = "published"
        self.assertEqual(ds.platform_state(row, "youtube"), "published")


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import Mock, patch
import requests
import facebook_direct as fb
import publisher
import renew_meta as renew
import youtube_direct
import publish_cooldowns as cooldown


def reply(code=200, **data):
    r = Mock(status_code=code)
    r.json.return_value = data
    if code >= 400:
        r.raise_for_status.side_effect = requests.HTTPError(response=r)
    return r


class Recovery(unittest.TestCase):
    def test_rejected_start_vs_uncertain_finish(self):
        for responses, expected in [
            ([reply(403, error={"code": 200})], "rejected"),
            ([reply(video_id="42", upload_url="https://rupload.facebook.com/video-upload/42"),
              reply(success=True), requests.Timeout()], "check_required")
        ]:
            session = Mock()
            session.post.side_effect = responses
            row = {}
            for _ in range(2):
                fb.submit(row, "https://res.cloudinary.com/v.mp4", "Gol",
                          ("root", {"Authorization": "Bearer test"}), Mock(), session)
            self.assertEqual(row["direct_facebook_status"], expected)
            self.assertEqual(session.post.call_count, len(responses))

    def test_completed_requires_public_post(self):
        for state in ["draft", "published"]:
            session = Mock()
            session.get.return_value = reply(status={"publishing_phase": {
                "status": "completed", "publish_status": state}}, permalink_url="/reel/42/")
            item = {"direct_facebook_id": "42"}
            fb.refresh(item, ("root", {}), session)
            self.assertEqual(item.get("direct_facebook_url"),
                             "https://www.facebook.com/reel/42/" if state == "published" else None)

    @patch("publisher.instagram_api_settings", return_value=("123", "test", "facebook", "root"))
    def test_unauthorized_disables_fallback(self, settings):
        session = Mock()
        session.get.return_value = reply(401)
        self.assertEqual(publisher.available_instagram_slots(session, 20), 0)

    def test_google_rejection_isolated(self):
        with patch.object(cooldown, "_state", {}):
            youtube_direct.log_error("oauth_refresh", requests.HTTPError(response=reply(400, error="invalid_grant")))
            self.assertFalse(cooldown.available("youtube_direct"))
            self.assertTrue(cooldown.available("zernio"))

    @patch("renew_meta.graph")
    def test_only_durable_authorized_pages(self, graph):
        info = dict(is_valid=True, app_id=renew.APP, expires_at=0,
                    scopes=["pages_show_list","pages_read_engagement","pages_manage_posts",
                            "instagram_basic","instagram_content_publish"])
        def responses():
            return [{"access_token":"long"}, {"data":[{"id":renew.PAGE,"access_token":"a"},
                    {"id":"321951794345631","access_token":"b"}]}, {"data":info},
                    {"id":renew.PAGE}, {"data":info}, {"id":"321951794345631"},
                    {"id":renew.IG,"username":"chaofelicevich"}]
        graph.side_effect = responses()
        self.assertEqual(renew.prepare("user","secret"), {"FB_PAGE_ACCESS_TOKEN":"a","IG_ACCESS_TOKEN":"b"})
        info["scopes"].remove("pages_manage_posts")
        graph.side_effect = responses()
        with self.assertRaisesRegex(ValueError, "pages_manage_posts"):
            renew.prepare("user","secret")

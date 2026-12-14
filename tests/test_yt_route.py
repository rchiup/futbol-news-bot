import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch, Mock
import youtube_recovery as yr
import facebook_direct as fb
import buffer_publish as bp


class Recovery(unittest.TestCase):
    @patch.dict(os.environ, {"BUFFER_API_KEY":"test","BUFFER_YOUTUBE_CHANNEL_ID":yr.CHANNEL,
                             "EDITOR_APPROVAL_ENABLED":"false"})
    def test_river_only_once(self):
        now = datetime(2026,12,13,18,15,tzinfo=timezone.utc)
        row = dict(id=yr.RIVER, buffer_youtube_status="check_required", reel_video_url=yr.RIVER_ASSET,
                   youtube_attempt_at="2026-12-13T16:49:08.259665+00:00")
        with patch.object(bp.cooldown, "_state", {}), patch.object(bp, "graphql") as api:
            api.side_effect = [{"dailyPostingLimits":[{"channelId":yr.CHANNEL,"isAtLimit":False}]},
                               {"createPost":{"post":{"id":"abc","status":"scheduled"}}}]
            for _ in range(2):
                yr.reconcile([row], now, True, Mock())
            self.assertEqual(row["buffer_youtube_id"],"abc")
            self.assertEqual(api.call_count,2)
            self.assertIn("type: short", api.call_args.args[0])
            self.assertNotIn("scheduled sent",api.call_args_list[0].args[0])

    def test_receipt(self):
        row = dict(id=yr.ARSENAL,buffer_youtube_status="check_required")
        yr.reconcile([row], datetime.now(timezone.utc), True, Mock())
        self.assertEqual(row["direct_youtube_id"],"A1Jsg02o-IE")
        self.assertEqual(row["direct_youtube_status"],"processing")

    @patch.dict(os.environ, {"FB_DIFUNDAMOS_TOKEN":"new","FB_PAGE_ACCESS_TOKEN":"old"})
    @patch.object(fb,"PAGE_ID",fb.DIFUNDAMOS)
    def test_rebrand_requires_id_and_name(self):
        client = Mock()
        reply = client.get.return_value
        reply.status_code = 200
        for pid, name in [(fb.ORIGINAL_PAGE,"Chaofelicevich"), (fb.DIFUNDAMOS,"Difundamos")]:
            reply.json.return_value = {"id":pid,"name":name}
            with self.assertRaises(RuntimeError):
                fb.page_access(client)
        reply.json.return_value = {"id":fb.DIFUNDAMOS,"name":"Chao Felicevich"}
        self.assertEqual(fb.page_access(client)[1]["Authorization"],"Bearer new")

    @patch.dict(os.environ, {"FB_DIFUNDAMOS_TOKEN":"new","FB_PAGE_ACCESS_TOKEN":"old"})
    @patch.object(fb,"PAGE_ID",fb.DIFUNDAMOS)
    def test_pending_and_approved(self):
        def response(pid, name):
            result = Mock(status_code=200)
            result.json.return_value = {"id":pid, "name":name}
            return result
        session = Mock()
        session.get.side_effect = [response(fb.DIFUNDAMOS,"Difundamos"),
                                   response(fb.ORIGINAL_PAGE,"Chaofelicevich"),
                                   response(fb.DIFUNDAMOS,"Chaofelicevich"),
                                   response("999","Chaofelicevich")]
        for target, token in [(fb.ORIGINAL_PAGE, "old"), (fb.DIFUNDAMOS, "new")]:
            access = fb.probe(session)
            self.assertEqual(access[2], target)
            self.assertEqual(access[1]["Authorization"], "Bearer " + token)
            session.post.return_value = Mock(status_code=400)
            fb.submit({}, "https://res.cloudinary.com/movie.mp4", "Gol", access, Mock(), session)
            self.assertTrue(session.post.call_args.args[0].endswith("/"+target+"/video_reels"))
        self.assertIsNone(fb.probe(session))

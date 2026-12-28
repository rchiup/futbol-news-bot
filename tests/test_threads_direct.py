import os
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
import requests

import threads_direct as t
from platform_strategy import discussion_text
from delivery_state import platform_state

now = datetime.now(timezone.utc)


def response(payload):
    r = Mock(status_code=200)
    r.json.return_value = payload
    return r


class ModerationTests(unittest.TestCase):
    @patch.object(t, "MODERATION_HOLD", True)
    @patch.dict(os.environ, {"THREADS_ACCESS_TOKEN":"test", "THREADS_ENABLED":"true"})
    def test_hold_stops_all_submissions(self):
        session = Mock()
        self.assertFalse(t.ready([], now, session))
        t.submit({}, "Partido", now, Mock(), session)
        session.request.assert_not_called()


@patch.object(t, "MODERATION_HOLD", False)
@patch.dict(os.environ, {"THREADS_ACCESS_TOKEN": "test", "THREADS_ENABLED":"true"})
class ThreadsTests(unittest.TestCase):
    def test_identity_and_clock(self):
        session = Mock()
        session.request.side_effect = [response({"id":1,"username":"other"}),
                                       response({"id":2,"username":"chaofelicevich"})]
        self.assertFalse(t.ready([], now, session))
        self.assertTrue(t.ready([], now, session))
        self.assertFalse(t.ready([{"threads_attempt_at":now.isoformat()}], now, session))

    def test_resume_limits(self):
        from datetime import timedelta
        session = Mock()
        rows = [{"threads_attempt_at": (now-timedelta(hours=h)).isoformat()} for h in (5,10,15)]
        self.assertFalse(t.ready(rows, now, session))
        self.assertFalse(t.slot_available(rows[:1], now))
        self.assertTrue(t.slot_available(rows[1:], now))
        self.assertTrue(t.slot_available([{"threads_attempt_at": (now-timedelta(hours=6)).isoformat()}], now))
        for story in t.QUARANTINE:
            t.submit({"id":story}, "Partido", now, Mock(), session)
        session.request.assert_not_called()

    def test_restriction_stops_followup(self):
        session = Mock()
        session.request.return_value = Mock(status_code=403)
        with patch.dict(t.publish_cooldowns._state, {}, clear=True):
            t.submit({}, "Partido", now, Mock(), session)
            self.assertFalse(t.enabled())
            t.submit({}, "Otro", now, Mock(), session)
            self.assertEqual(session.request.call_count, 1)

    def test_missing_secret(self):
        with patch.dict(os.environ, {"THREADS_ACCESS_TOKEN":"", "IG_ACCESS_TOKEN":"other"}):
            self.assertFalse(t.enabled())

    def test_timeout(self):
        session=Mock()
        session.request.side_effect=requests.Timeout()
        row={}
        for _ in range(2):
            t.submit(row,"Partido",now,Mock(),session)
        self.assertEqual(session.request.call_count,1)
        self.assertEqual(platform_state(row,"threads"),"verify_pending")

    def test_confirm(self):
        session=Mock()
        session.request.side_effect=[response({"id":"72"}),response({"id":"72","username":"chaofelicevich",
                                      "permalink":"https://www.threads.com/@chaofelicevich/post/example"})]
        row={}
        t.submit(row,"Gol",now,Mock(),session)
        self.assertEqual(platform_state(row,"threads"),"published")
        self.assertEqual(session.request.call_args_list[0].kwargs["data"]["media_type"],"TEXT")

    def test_skip_recent_duplicate_and_no_tags(self):
        row = dict(headline="Boca cuestiona el arbitraje",caption="Boca criticó el fallo.",source="Olé")
        text = t.original_text(row, [], now)
        self.assertIn("Boca", text)
        self.assertNotIn("#", text)
        self.assertFalse(t.original_text(row,[dict(row,threads_attempt_at=now.isoformat())], now))

    def test_copy(self):
        row=dict(headline="Boca cuestiona el arbitraje",caption="Boca criticó el fallo.",source="Olé")
        self.assertEqual(discussion_text(row).count("?"),1)
        self.assertNotIn("Fuente: Olé",discussion_text(row))
        self.assertTrue(discussion_text(row,"Boca criticó el fallo. Foto: Juan").endswith("Foto: Juan"))
        self.assertEqual(discussion_text(dict(row,caption="x"*501)),"")

import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
import requests

import alerts
import threads_check
import threads_direct as t
from platform_strategy import discussion_text
from delivery_state import platform_state

now = datetime.now(timezone.utc)


def response(payload):
    r = Mock(status_code=200)
    r.json.return_value = payload
    return r


class ModerationTests(unittest.TestCase):
    @patch.dict(os.environ, {"THREADS_ACCESS_TOKEN":"test", "THREADS_ENABLED":"true"})
    def test_rests_until_the_resume_date(self):
        with patch.dict(t.publish_cooldowns._state, {}, clear=True):
            with patch.object(t, "RESUME_AT", (now + timedelta(hours=1)).isoformat()):
                self.assertFalse(t.enabled())
            with patch.object(t, "RESUME_AT", (now - timedelta(hours=1)).isoformat()):
                self.assertTrue(t.enabled())

    @patch.object(t, "RESUME_AT", "2026-01-01T00:00:00+00:00")
    @patch.object(t, "MODERATION_HOLD", True)
    @patch.dict(os.environ, {"THREADS_ACCESS_TOKEN":"test", "THREADS_ENABLED":"true"})
    def test_hold_stops_all_submissions(self):
        session = Mock()
        self.assertFalse(t.ready([], now, session))
        t.submit({}, "Partido", now, Mock(), session)
        session.request.assert_not_called()


@patch.object(t, "RESUME_AT", "2026-01-01T00:00:00+00:00")
@patch.object(t, "MODERATION_HOLD", False)
@patch.dict(os.environ, {"THREADS_ACCESS_TOKEN": "test", "THREADS_ENABLED":"true"})
class ThreadsTests(unittest.TestCase):
    def test_identity_and_clock(self):
        session = Mock()
        session.request.side_effect = [response({"id":1,"username":"other"}),
                                       response({"id":2,"username":"chaofelicevich"}),
                                       response({"data":[]})]
        self.assertFalse(t.ready([], now, session))
        self.assertTrue(t.ready([], now, session))
        self.assertFalse(t.ready([{"threads_attempt_at":now.isoformat()}], now, session))

    def test_one_post_a_day(self):
        session = Mock()
        sent = lambda hours: [{"threads_attempt_at": (now-timedelta(hours=hours)).isoformat()}]
        self.assertFalse(t.ready(sent(23), now, session))
        with patch.dict(os.environ, {"THREADS_GAP_MINUTES": "30"}):
            self.assertFalse(t.slot_available(sent(23), now))
        self.assertTrue(t.slot_available(sent(24), now))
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

    def test_copy(self):
        row=dict(headline="Boca cuestiona el arbitraje",caption="Boca criticó el fallo.",source="Olé")
        self.assertEqual(discussion_text(row).count("?"),1)
        self.assertNotIn("Fuente: Olé",discussion_text(row))
        self.assertTrue(discussion_text(row,"Boca criticó el fallo. Foto: Juan").endswith("Foto: Juan"))
        self.assertEqual(discussion_text(dict(row,caption="x"*501)),"")


@patch.object(t, "RESUME_AT", "2026-01-01T00:00:00+00:00")
@patch.object(t, "MODERATION_HOLD", False)
@patch.dict(os.environ, {"THREADS_ACCESS_TOKEN": "test", "THREADS_ENABLED":"true"})
class RemovalTests(unittest.TestCase):
    later = datetime(2027, 1, 10, 15, tzinfo=timezone.utc)

    def sent(self, identifier, days):
        return {"id": "n" + identifier, "direct_threads_id": identifier, "direct_threads_status": "published",
                "threads_attempt_at": (self.later - timedelta(days=days)).isoformat()}

    def ready(self, queue, listed):
        session = Mock()
        session.request.side_effect = [response({"id": 2, "username": "chaofelicevich"}),
                                       response({"data": [{"id": i} for i in listed]})]
        return t.ready(queue, self.later, session), session

    def test_continues_while_posts_are_still_listed(self):
        queue = [self.sent("71", 2), self.sent("72", 1)]
        with patch.dict(t.publish_cooldowns._state, {}, clear=True):
            self.assertTrue(self.ready(queue, ["72", "71"])[0])
        self.assertFalse(any("threads_removed_at" in row for row in queue))

    def test_missing_post_stops_the_lane_until_reviewed(self):
        queue = [self.sent("71", 2), self.sent("72", 1)]
        with patch.dict(t.publish_cooldowns._state, {}, clear=True):
            self.assertFalse(self.ready(queue, ["71"])[0])
        self.assertNotIn("threads_removed_at", queue[0])
        self.assertIn("threads_removed_at", queue[1])
        with patch.dict(t.publish_cooldowns._state, {}, clear=True):
            self.assertFalse(self.ready(queue, ["71", "72"])[0])
        found = alerts.evaluate(queue, {}, {}, self.later)
        self.assertIn("threads_post_removed", found)

    def test_does_not_post_if_removals_are_invisible(self):
        with patch.dict(t.publish_cooldowns._state, {}, clear=True):
            self.assertFalse(self.ready([], [next(iter(t.KNOWN_REMOVED))])[0])

    def test_unreadable_list_holds(self):
        session = Mock()
        session.request.side_effect = [response({"id": 2, "username": "chaofelicevich"}), response({})]
        self.assertFalse(t.ready([], self.later, session))


class OpinionTests(unittest.TestCase):
    text = ("River le renovó a Juanfer Quintero por un año. Para mí es una decisión acertada: "
            "el equipo pierde claridad cuando falta Quintero y encontrar otro jugador así cuesta mucho más que un año de contrato.")

    def story(self, **changes):
        return {"id": "a", "title": "River renovó a Juanfer Quintero por un año",
                "description": "River y Juanfer Quintero firmaron un año más de contrato.",
                "headline": "River renovó a Juanfer Quintero por un año",
                "caption": "River extendió el contrato de Juanfer Quintero hasta fin de temporada.",
                "ai_generated_at": now.isoformat(), "source_url": "https://example.com/a", **changes}

    def test_accepts_a_marked_and_sourced_opinion(self):
        self.assertEqual(t.check_opinion({"texto": self.text}, self.story(), []), self.text)

    def test_rejects_unsafe_copy(self):
        for text in (self.text.replace("Para mí es", "Es"), self.text + " ¿Vos qué pensás?", self.text + " #River",
                     self.text + " Guardiola haría lo mismo.", self.text + " Vale 20 millones.",
                     self.text + " Es un jugador clave.", self.text.replace("cuando falta", "sin"),
                     self.text + " Lo pidió el técnico Pérez.", "Para mí está bien."):
            with self.assertRaises(ValueError, msg=text):
                t.check_opinion({"texto": text}, self.story(), [])
        with self.assertRaises(ValueError):
            t.check_opinion({"texto": self.text}, self.story(), [{"threads_text": self.text}])

    def test_skips_templates_and_delicate_or_repeated_stories(self):
        self.assertTrue(t.eligible(self.story(), [], now))
        for changes in ({"match_result": [{}]}, {"fixture_final": True}, {"archive_era": "2005"},
                        {"title": "Detuvieron al jefe de la barra"}, {"ai_generated_at": None}):
            self.assertFalse(t.eligible(self.story(**changes), [], now), changes)
        self.assertFalse(t.eligible(self.story(), [self.story(threads_attempt_at=now.isoformat())], now))

    def test_no_opinion_means_no_post_and_attempts_are_bounded(self):
        row = self.story()
        with patch.object(t.free_llm, "providers", return_value=["groq"]), \
                patch.object(t.free_llm, "generate", side_effect=ValueError("x")) as generate:
            self.assertEqual(t.opinion(row, [row], now), "")
            self.assertEqual(t.opinion(row, [row], now), "")
            self.assertEqual(t.opinion(self.story(id="b"), [row], now), "")
            self.assertEqual(generate.call_count, 1)


class CheckTests(unittest.TestCase):
    def test_check_only_reads(self):
        session = Mock()
        session.request.return_value = response({"data": [{"id": threads_check.KNOWN_LIVE}]})
        with patch.dict(os.environ, {"THREADS_ACCESS_TOKEN": "test"}):
            threads_check.removals(session)
        self.assertEqual([call.args[0] for call in session.request.call_args_list], ["GET"])
        story = OpinionTests().story(published_at=now.isoformat())
        with patch.object(t, "opinion", return_value="Para mí está bien."), patch.object(t, "submit") as submit:
            threads_check.samples([story], now)
        submit.assert_not_called()
        self.assertNotIn("threads_opinion_at", story)


if __name__ == "__main__":
    unittest.main()

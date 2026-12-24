import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
import requests

import delivery_scheduler
import delivery_state
import editor_approval
import twitter_buffer as x

NOW = datetime(2026,12,12,5,tzinfo=timezone.utc)


class TwitterBufferTests(unittest.TestCase):
    def test_opinion_and_source(self):
        post = x.compose({"headline":"Boca cuestiona el arbitraje", "source":"Olé"})
        self.assertIn("¿", post)
        self.assertIn("Boca cuestiona el arbitraje", post)
        self.assertNotIn("Fuente: Olé", post)
        self.assertFalse(x.compose({"headline":"a"*281}))
        self.assertFalse(x.compose({"headline":"Mira @spam"}))

    def test_penalties(self):
        post = x.compose({"headline":"Boca 1-1 River","fixture_final":True,
                          "competition_label":"Copa Argentina","caption":"Se definió por penales."})
        self.assertIn("1-1 River | Copa Argentina (penales)",post)

    @patch.dict(os.environ,{"ENABLE_TWITTER":"true","BUFFER_API_KEY":"dummy"})
    def test_independent_clock_and_provider_pause(self):
        with patch("publish_cooldowns._state",{}):
            self.assertTrue(x.due([{"youtube_attempt_at":NOW.isoformat()}],NOW))
            self.assertFalse(x.due([{"twitter_attempt_at":NOW.isoformat()}],NOW))
        with patch("publish_cooldowns._state",{"buffer":(NOW+timedelta(days=1)).isoformat()}):
            self.assertFalse(x.due([],NOW))

    def test_text_only_and_confirmation(self):
        row={}
        with patch("buffer_publish.graphql",return_value={"createPost":{"post":{"id":"123","status":"sent"}}}) as gql:
            x.submit(row,"Un gol",NOW,Mock())
            mutation = gql.call_args.args[0]
            self.assertIn(x.CHANNEL,mutation)
            self.assertNotIn("assets",mutation)
            self.assertIn("shareNow",mutation)
        self.assertEqual(delivery_state.platform_state(row,"twitter"),"verify_pending")
        self.assertEqual(delivery_scheduler.verification_due([row],NOW+timedelta(hours=1),lambda _:True),[(row,"buffer","twitter")])
        row["buffer_twitter_url"]="https://x.com/chaofelicevich/status/123"
        self.assertEqual(delivery_state.platform_state(row,"twitter"),"published")

    def test_ambiguous_submission_never_repeated(self):
        row={}
        with patch("buffer_publish.graphql",side_effect=requests.Timeout) as gql:
            for _ in range(2):
                x.submit(row,"Gol",NOW,Mock())
            self.assertEqual(gql.call_count,1)
            self.assertEqual(row["buffer_twitter_status"],"check_required")

    def test_platform_rejection(self):
        row={"id":"story"}
        editor_approval.apply([row],[{"number":8,"user":{"login":"rchiup"},"title":"EDITOR reject twitter story"}])
        self.assertEqual(editor_approval.action(row,"twitter"),"reject")
        self.assertIsNone(editor_approval.action(row,"instagram"))

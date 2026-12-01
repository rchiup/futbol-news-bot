import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import alerts

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)


class AlertTests(unittest.TestCase):
    def test_detects_stale_engine_and_silence(self):
        found = alerts.evaluate([], {"checked_at_utc": (NOW - timedelta(hours=2)).isoformat()}, {}, NOW)
        self.assertIn("engine_heartbeat_stale", found)
        self.assertIn("no_instagram_posts_3h", found)

    def test_healthy_state_has_no_errors(self):
        queue = [{"instagram_media_id": "1", "posted_at": (NOW - timedelta(minutes=20)).isoformat()}]
        found = alerts.evaluate(queue, {"checked_at_utc": NOW.isoformat()},
                                {"providers": {"gemini": {"circuit_open": False, "demoted": False}}}, NOW)
        self.assertEqual(found, {})

    def test_auth_and_llm_outage(self):
        queue = [{"status": "publish_error", "error": "meta_http_401_redacted", "format_attempt_at": NOW.isoformat()}] * 3
        llm = {"providers": {"groq": {"circuit_open": True}, "openrouter": {"demoted": True}}}
        found = alerts.evaluate(queue, {"checked_at_utc": NOW.isoformat()}, llm, NOW)
        for key in ("instagram_auth", "instagram_consecutive_failures", "llm_all_down", "llm_demoted_openrouter"):
            self.assertIn(key, found)

    def test_same_problem_is_not_announced_every_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alerts.json"
            first = alerts.update({"x": {"severity": "error", "message": "m"}}, NOW, path)
            again = alerts.update({"x": {"severity": "error", "message": "m"}}, NOW + timedelta(minutes=15), path)
            later = alerts.update({"x": {"severity": "error", "message": "m"}}, NOW + timedelta(hours=7), path)
            gone = alerts.update({}, NOW + timedelta(hours=8), path)
            self.assertEqual((len(first), len(again), len(later), len(gone)), (1, 0, 1, 0))
            self.assertIn('"resolved_at"', path.read_text())


if __name__ == "__main__":
    unittest.main()

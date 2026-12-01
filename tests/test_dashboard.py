import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import dashboard

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)


class DashboardTests(unittest.TestCase):
    def build(self, queue, extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "data" / "queue.json").write_text(json.dumps(queue))
            for name, body in (extra or {}).items():
                (root / "data" / name).write_text(json.dumps(body))
            return dashboard.build(root, now=NOW)

    def test_missing_metrics_render_as_sin_datos_not_zero(self):
        page = self.build([])
        self.assertIn("sin datos", page)
        self.assertNotIn(">0 min<", page)

    def test_escapes_headlines_and_never_shows_tokens(self):
        row = {"id": "x", "instagram_media_id": "1", "posted_at": (NOW - timedelta(hours=1)).isoformat(),
               "headline": "<script>alert(1)</script>", "zernio_tiktok_status": "published",
               "zernio_tiktok_url": "javascript:alert(1)", "access_token": "EAAG-secret"}
        page = self.build([row])
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("javascript:alert", page)
        self.assertNotIn("EAAG-secret", page)

    def test_active_alerts_are_listed(self):
        page = self.build([], {"alerts.json": {"active": {"instagram_auth": {"severity": "error", "message": "token", "since": NOW.isoformat()}}}})
        self.assertIn("instagram_auth", page)


if __name__ == "__main__":
    unittest.main()

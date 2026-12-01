import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import obs


class ObsTests(unittest.TestCase):
    def test_event_is_json_and_redacts_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "e.jsonl"
            with patch.object(obs, "LOG", log), patch.dict(os.environ, {"GITHUB_RUN_ID": "42"}):
                obs.event("publish", "error", story_id="s1", platform="tiktok",
                          error_code="401 Bearer abc.def access_token=EAAGxxxxxxxxxxxxxxxx",
                          token="EAAG-should-not-appear")
            rec = json.loads(log.read_text().strip())
        self.assertEqual((rec["run_id"], rec["stage"], rec["platform"]), ("42", "publish", "tiktok"))
        self.assertNotIn("EAAG", json.dumps(rec))
        self.assertNotIn("abc.def", rec["error_code"])
        self.assertNotIn("token", rec)


if __name__ == "__main__":
    unittest.main()

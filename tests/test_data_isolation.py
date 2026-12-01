"""Regression: running the suite must never modify committed production data."""
import hashlib
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WATCHED = ("engine_status.json", "queue.json", "llm_free_usage.json", "news.json")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


class DataIsolationTests(unittest.TestCase):
    def test_editorial_suite_leaves_production_data_untouched(self):
        before = {name: digest(ROOT / "data" / name) for name in WATCHED}
        subprocess.run([sys.executable, "-m", "unittest", "-q", "tests.test_editorial"],
                       cwd=ROOT, capture_output=True, timeout=300)
        after = {name: digest(ROOT / "data" / name) for name in WATCHED}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()

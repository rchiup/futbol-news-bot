"""Write redacted results of unit tests to a GitHub-readable JSON report."""
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import os
import sys

# Production runs (DIAGNOSE_FAST=1) keep the safety gate on publishing,
# quality and routing logic but skip slow media/meta tests that CI already
# runs on every code push.
SLOW = {"test_reels", "test_data_isolation"}
if os.getenv("DIAGNOSE_FAST") == "1":
    modules = sorted(p.stem for p in Path("tests").glob("test_*.py") if p.stem not in SLOW)
    args = [sys.executable, "-m", "unittest", "-v", *modules]
    cwd = "tests"
else:
    args = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
    cwd = None
env = {**os.environ, "PYTHONPATH": str(Path.cwd())}
result = subprocess.run(args, capture_output=True, text=True, timeout=240, cwd=cwd, env=env)
output = Path("data/health_v2.json")
content_mode = "fast" if os.getenv("DIAGNOSE_FAST") == "1" else "full"
output.parent.mkdir(parents=True, exist_ok=True)
content = {
    "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    "mode": content_mode,
    "tests_ok": result.returncode == 0,
    "exit_code": result.returncode,
    "output_tail": (result.stdout + "\n" + result.stderr)[-3000:],
}
output.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("Tests:", "PASS" if content["tests_ok"] else "FAIL")
if result.returncode:
    print(content["output_tail"])
raise SystemExit(result.returncode)

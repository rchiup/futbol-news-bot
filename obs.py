"""Structured JSON event log: follow one story from detection to publication.

One JSON object per line in output/logs/events.jsonl (uploaded as a workflow
artifact, 14-day retention) and echoed to stdout as ``[EVENT] {...}``.
Values are scrubbed: anything that looks like a credential is dropped.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

LOG = Path(os.getenv("EVENT_LOG", str(Path(__file__).resolve().parent / "output" / "logs" / "events.jsonl")))
STAGES = ("detect", "classify", "dedupe", "verify", "generate", "photo_search", "photo_select",
          "render", "validate", "publish", "confirm", "metrics")
SECRETISH = re.compile(r"(?:EAA[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{10,}|gsk_[A-Za-z0-9]{10,}|AIza[0-9A-Za-z_-]{20,}|"
                       r"Bearer\s+\S+|access_token=\S+|[A-Fa-f0-9]{40,})")
FORBIDDEN_KEYS = {"token", "access_token", "api_key", "secret", "authorization", "password"}


def _clean(value):
    if isinstance(value, str):
        return SECRETISH.sub("[redacted]", value)[:300]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _clean(str(value))


def event(stage, result, story_id=None, platform=None, provider=None, duration_ms=None,
          error_code=None, block_reason=None, next_action=None, **extra):
    record = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "run_id": os.getenv("GITHUB_RUN_ID", "local"), "stage": stage, "result": result,
              "story_id": story_id, "platform": platform, "provider": provider,
              "duration_ms": duration_ms, "error_code": error_code,
              "block_reason": block_reason, "next_action": next_action}
    for key, value in extra.items():
        if key.lower() not in FORBIDDEN_KEYS:
            record[key] = value
    record = {k: _clean(v) for k, v in record.items() if v is not None}
    line = json.dumps(record, ensure_ascii=False)
    print("[EVENT] " + line)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    return record


class timer:
    def __init__(self):
        self.start = time.monotonic()

    @property
    def ms(self):
        return int((time.monotonic() - self.start) * 1000)

"""Read-only check of the real Threads account and sample opinions. Never publishes."""
import copy
from datetime import datetime, timedelta, timezone
import json
import time
from pathlib import Path

import requests

import free_llm
import threads_direct
from delivery_scheduler import timestamp

QUEUE = Path(__file__).resolve().parent / "data" / "queue.json"
KNOWN_LIVE = "18031850564871541"  # "Chelsea no paga 100 millones por Alex Scott", still up on Dec 28.


def removals(session=requests):
    listed = {str(post.get("id")) for post in threads_direct.request(
        session, "GET", "/me/threads", params={"fields": "id", "limit": 100})["data"]}
    print(f"Listed posts: {len(listed)}")
    print(f"Live post listed: {KNOWN_LIVE in listed}")
    print(f"Removed posts still listed: {len(listed & threads_direct.KNOWN_REMOVED)} of {len(threads_direct.KNOWN_REMOVED)}")


def samples(queue, now, wanted=3, tries=5):
    recent = [row for row in queue if (stamp := timestamp(row.get("published_at"))) and now - stamp < timedelta(hours=24)
              and row.get("caption")]
    # Attempts made here must not count against the real daily limit.
    history = [{k: v for k, v in row.items() if k != "threads_opinion_at"} for row in queue if row.get("threads_text")]
    original = threads_direct.check_opinion

    def explained(raw, row, rows):
        try:
            return original(raw, row, rows)
        except ValueError as exc:
            print(f"  rejected ({exc}): {str(raw.get('texto'))[:450]}")
            raise

    threads_direct.check_opinion = explained
    done = 0
    deadline = time.monotonic() + 240
    try:
        for row in sorted(recent, key=lambda row: str(row.get("published_at")), reverse=True):
            row = copy.deepcopy(row)
            row.pop("threads_opinion_at", None)
            if done >= wanted or tries <= 0 or time.monotonic() > deadline:
                break
            if not threads_direct.eligible(row, history, now):
                continue
            tries -= 1
            print("Story: " + str(row.get("headline")))
            started = time.monotonic()
            text = threads_direct.opinion(row, history, now)
            print(f"  {time.monotonic() - started:.0f} s")
            if text:
                done += 1
                print("  OPINION: " + text)
    finally:
        threads_direct.check_opinion = original
    print(f"Valid opinions: {done}")


if __name__ == "__main__":
    try:
        removals()
    except (requests.RequestException, ValueError, KeyError) as exc:
        print("Account check failed: " + type(exc).__name__ + " " + str(exc)[:80])
    print("Providers: " + ", ".join(free_llm.providers()))
    samples(json.loads(QUEUE.read_text(encoding="utf-8")), datetime.now(timezone.utc))

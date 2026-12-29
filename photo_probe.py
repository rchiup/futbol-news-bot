"""Re-run photo selection on recently published stories and compare. Never publishes."""
from __future__ import annotations
import copy
import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import editorial
import photo_bank

OUT = Path("data/photo_diagnostics.json")
PREVIEWS = Path("output/photo-proof")
STORIES = 60
BUDGET_SECONDS = 780


def describe(info):
    info = info or {}
    return {k: info.get(k) for k in ("subject", "commons_filename", "taken", "width", "height", "license", "entity_kind")}


def main():
    queue = json.loads(Path("data/queue.json").read_text(encoding="utf-8"))
    stories = [x for x in queue if x.get("instagram_media_id") and not x.get("match_result")]
    stories = sorted(stories, key=lambda x: x.get("posted_at") or "")[-STORIES:]
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + BUDGET_SECONDS
    results = []
    for story in reversed(stories):
        if time.monotonic() >= deadline:
            break
        item = copy.deepcopy(story)
        for key in ("portrait_info", "photo_checked_at"):
            item.pop(key, None)
        row = {"headline": item.get("headline"), "before": describe(story.get("portrait_info")) if story.get("photo_used") else None}
        try:
            card = editorial.make_card(item, lookup=True, network_lookup=True)
            shutil.copyfile(card, PREVIEWS / (item["id"] + ".jpg"))
            row["after"] = describe(item.get("portrait_info")) if item.get("photo_used") else None
            row["quality"] = photo_bank.quality(item["portrait_info"]) if item.get("photo_used") else None
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        results.append(row)
        print("PHOTO CHECK:", json.dumps(row, ensure_ascii=False))
    data = {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "stories": len(results),
            "with_photo_before": sum(bool(r["before"]) for r in results),
            "with_photo_after": sum(bool(r.get("after")) for r in results), "results": results}
    OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("With photo:", data["with_photo_before"], "->", data["with_photo_after"], "of", len(results))


if __name__ == "__main__":
    main()

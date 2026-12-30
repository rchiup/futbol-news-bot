"""Re-run photo selection on recently published stories and compare. Never publishes."""
from __future__ import annotations
import base64
import copy
import io
import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

import editorial
import photo_bank
from shirts import suits

OUT = Path("data/photo_diagnostics.json")
PREVIEWS = Path("output/photo-proof")
STORIES = 40
BUDGET_SECONDS = 1080


def describe(info):
    info = info or {}
    return {k: info.get(k) for k in ("subject", "commons_filename", "taken", "width", "height", "license", "entity_kind")}


def check_sources():
    """Which photo hosts answer this runner, and how."""
    import requests
    from portraits import USER_AGENT
    base = "https://upload.wikimedia.org/wikipedia/commons/"
    bank = photo_bank.load_bank()
    big = next(p for p in bank.values() if (p.get("width") or 0) > 1500 and "/commons/" in p["image_url"] and "/thumb/" not in p["image_url"])
    path = big["image_url"].split("?")[0].removeprefix(base)
    urls = {"original": base + path, "thumb1280": f"{base}thumb/{path}/1280px-{path.split('/')[-1]}",
            "thumb960": f"{base}thumb/{path}/960px-{path.split('/')[-1]}",
            "openverse20": "https://api.openverse.org/v1/images/?q=arsenal+stadium&page_size=20",
            "openverse30": "https://api.openverse.org/v1/images/?q=arsenal+stadium&page_size=30"}
    for name, url in urls.items():
        for _ in range(2):
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20)
            print("SOURCE", name, r.status_code, "retry-after", r.headers.get("Retry-After"), len(r.content),
                  r.text[:160].replace("\n", " ") if r.status_code >= 400 else "")


def audit_published(queue, since="2026-12-29"):
    """Is each photo already published confirmed by the person's own Wikidata entry or Wikipedia article?"""
    seen = {}
    for story in queue:
        info = story.get("portrait_info") or {}
        if not story.get("photo_used") or (story.get("posted_at") or "") < since or info.get("entity_kind") == "club":
            continue
        name, filename = info.get("subject") or "", str(info.get("commons_filename") or "").replace("_", " ")
        if filename not in seen:
            try:
                session = photo_bank.requests
                qid = info.get("entity_qid") or info.get("wikidata_id") or photo_bank.resolve(name, "person", session)
                official = {f.replace("_", " ") for f in photo_bank.values(photo_bank.claims_for(qid, session), "P18") if isinstance(f, str)}
                seen[filename] = "wikidata" if filename in official else "wikipedia" if photo_bank.used_in_biography([filename], qid) else "NOT CONFIRMED"
            except Exception as exc:
                seen[filename] = f"unknown {type(exc).__name__}"
            time.sleep(1)
        print("AUDIT", story["posted_at"][:16], seen[filename], "|", name, "|", filename, "|", story.get("headline"))


def contact_sheet(cards, columns=6):
    """Small overview, also printed to the log so it can be reviewed without the artifact."""
    if not cards:
        return
    width, height = 324, 405
    sheet = Image.new("RGB", (columns * width, -(-len(cards) // columns) * height))
    for n, card in enumerate(sorted(cards)):
        with Image.open(card) as image:
            sheet.paste(image.resize((width, height)), (n % columns * width, n // columns * height))
    data = io.BytesIO()
    sheet.save(data, "JPEG", quality=72)
    encoded = base64.b64encode(data.getvalue()).decode()
    for start in range(0, len(encoded), 4000):
        print("SHEET " + encoded[start:start + 4000])


def main():
    check_sources()
    queue = json.loads(Path("data/queue.json").read_text(encoding="utf-8"))
    audit_published(queue)
    stories = [x for x in queue if x.get("instagram_media_id") and not x.get("match_result")]
    stories = sorted(stories, key=lambda x: x.get("posted_at") or "")[-STORIES:]
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + BUDGET_SECONDS
    results, with_photo = [], set()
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
            if row["after"]:
                with_photo.add(item["id"])
            row["shirt"] = suits(item["portrait_info"], item, photo_bank.known_teams(item["portrait_info"])) if item.get("photo_used") else None
            row["quality"] = photo_bank.quality(item["portrait_info"]) if item.get("photo_used") else None
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        results.append(row)
        time.sleep(7)  # The live bot looks up a few stories per run, not sixty at once.
        print("PHOTO CHECK:", json.dumps(row, ensure_ascii=False))
    data = {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "stories": len(results),
            "with_photo_before": sum(bool(r["before"]) for r in results),
            "with_photo_after": sum(bool(r.get("after")) for r in results), "results": results}
    OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    contact_sheet([p for p in PREVIEWS.glob("*.jpg") if p.stem in with_photo])
    print("With photo:", data["with_photo_before"], "->", data["with_photo_after"], "of", len(results))


if __name__ == "__main__":
    main()

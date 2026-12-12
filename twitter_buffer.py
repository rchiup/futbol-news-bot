"""Text-first delivery for @chaofelicevich on X, independent of video rendering."""
import json
import os
import re
import requests

import buffer_publish
import delivery_scheduler
import publish_cooldowns
from platform_strategy import headline, hot_hook

# Public channel identifier, verified against Buffer. Never fall back to another profile.
CHANNEL = "6b1ccbf05ead0a865da2d5e1"


def due(queue, now):
    return (os.getenv("ENABLE_TWITTER", "").lower() == "true"
            and buffer_publish.configured() and publish_cooldowns.available("buffer", now)
            and delivery_scheduler.due(queue, "twitter", now, 60))


def compose(row):
    title = headline(row)
    if not row.get("headline") or not title or re.search(r"https?://|@\w", row["headline"]):
        return ""
    if row.get("fixture_final"):
        title = "FINAL · " + title
        if row.get("competition_label"):
            title += " | " + row["competition_label"]
        if "Se definió por penales" in row.get("caption", ""):
            title += " (penales)"
    source = " ".join(str(row.get("source") or "").split())
    if re.search(r"@|https?://", source):
        return ""
    base = title + ("\n\nFuente: " + source if source else "")
    question = hot_hook(row) if "?" not in title else ""
    # Conservative weighted length for Spanish and non-Latin alphabets.
    def fits(text):
        return sum(1 if ord(c) <= 0x10ff else 2 for c in text) <= 280
    if question and fits(question + "\n\n" + base):
        return question + "\n\n" + base
    return base if fits(base) else ""


def submit(row, text, now, persist, session=requests):
    if not text or not delivery_scheduler.pending_platform(row, "twitter"):
        return
    mutation = """mutation { createPost(input: {
        channelId: %s text: %s schedulingType: automatic mode: shareNow
        aiAssisted: true needsApproval: false
    }) {
        ... on PostActionSuccess { post { id status externalLink error { message } } }
        ... on MutationError { message }
    } }""" % (json.dumps(CHANNEL), json.dumps(text, ensure_ascii=False))
    row.update(twitter_attempt_at=now.isoformat(), buffer_twitter_status="submitting")
    persist()
    try:
        result = buffer_publish.graphql(mutation, session).get("createPost") or {}
        post = result.get("post") or {}
        if post.get("id"):
            row["buffer_twitter_id"] = str(post["id"])
            row["buffer_twitter_status"] = str(post.get("status") or "accepted").lower()
            if post.get("externalLink"):
                row["buffer_twitter_url"] = post["externalLink"]
            if post.get("error"):
                row["buffer_twitter_error"] = buffer_publish.classify_error(post["error"].get("message", ""))
        elif result.get("message"):
            row.update(buffer_twitter_status="rejected",
                       buffer_twitter_error=buffer_publish.classify_error(result["message"]))
        else:
            row["buffer_twitter_status"] = "check_required"
    except Exception as exc:
        # Do not repeat a possibly accepted mutation after a timeout.
        if getattr(getattr(exc, "response", None), "status_code", None) == 429:
            row.update(buffer_twitter_status="rejected", buffer_twitter_error="rate_limit")
        else:
            row.update(buffer_twitter_status="check_required", buffer_twitter_error=type(exc).__name__)
    persist()
    print("[X] @chaofelicevich", row["buffer_twitter_status"])

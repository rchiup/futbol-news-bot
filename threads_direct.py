"""Text-only Threads lane. Never reuse Facebook or Instagram credentials."""
from datetime import timedelta
import os
from urllib.parse import urlsplit
import requests
from delivery_scheduler import pending_platform, due, timestamp
from platform_strategy import discussion_text, clean
from difflib import SequenceMatcher
import publish_cooldowns

ROOT = "https://graph.threads.net/v1.0"


# Threads kept removing posts as spam (Dec 26-28) even at 3 a day. Nothing is
# sent while this is True. Set it to False only after reviewing Account Status.
MODERATION_HOLD = True

# Dec 25 removals: confirmed Nadalich and probable Argentina-Brazil. Never resubmit.
QUARANTINE = {"6cc4b157cb9ba999777f", "ec3132a363310f8c4eb4"}


def enabled():
    return (not MODERATION_HOLD
            and os.getenv("THREADS_ENABLED", "true").lower() == "true"
            and bool(os.getenv("THREADS_ACCESS_TOKEN", "").strip())
            and publish_cooldowns.available("threads"))


def request(session, method, path, **kwargs):
    response = session.request(method, ROOT + path, timeout=20, allow_redirects=False,
                               headers={"Authorization":"Bearer " + os.environ["THREADS_ACCESS_TOKEN"].strip()},
                               **kwargs)
    publish_cooldowns.observe("threads", response)
    if response.status_code in (401, 403):
        publish_cooldowns.defer("threads", minutes=1440)
    if response.status_code != 200:
        raise ValueError("Threads HTTP " + str(response.status_code))
    return response.json()


def slot_available(queue, now):
    if not enabled():
        return False
    recent = [row for row in queue if (stamp := timestamp(row.get("threads_attempt_at")))
              and now - timedelta(hours=24) < stamp <= now]
    if len(recent) >= 3 or any(row.get("direct_threads_status") in ("check_required", "submitting") for row in recent):
        return False
    if not due(queue, "threads", now, max(360, int(os.getenv("THREADS_GAP_MINUTES", "360")))):
        return False
    return True


def ready(queue, now, session=requests):
    if not slot_available(queue, now):
        return False
    try:
        profile = request(session, "GET", "/me", params={"fields":"id,username"})
        return bool(profile.get("id") and str(profile.get("username")).lower()=="chaofelicevich")
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        print("[THREADS] Account check failed, holding submissions")
        return False


def refresh(row, now, session=requests):
    identifier = str(row.get("direct_threads_id") or "")
    if not identifier.isdigit() or not enabled():
        return
    row["direct_threads_checked_at"] = now.isoformat()
    try:
        post = request(session, "GET", "/" + identifier, params={"fields":"id,permalink,username"})
        url = post.get("permalink") or ""
        if (str(post.get("id")) == identifier and str(post.get("username")).lower() == "chaofelicevich"
                and urlsplit(url).scheme == "https" and urlsplit(url).hostname in
                {"www.threads.com","threads.com","www.threads.net","threads.net"}):
            row.update(direct_threads_status="published", direct_threads_url=url)
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        print("[THREADS] Confirmation pending")


def original_text(row, queue, now):
    """No boilerplate topic tags, unsolicited mentions or repeated copy."""
    if row.get("id") in QUARANTINE:
        return ""
    text = discussion_text(row)
    parts = text.split("\n\n")
    if parts[-1].startswith("#"):
        parts.pop()
    text = "\n\n".join(parts).strip()
    if not text or "@" in text:
        return ""
    body = clean(row.get("caption")).casefold()
    for previous in queue:
        stamp = timestamp(previous.get("threads_attempt_at"))
        if not stamp or stamp < now - timedelta(days=7):
            continue
        if row.get("source_url") and row["source_url"] == previous.get("source_url"):
            return ""
        if body and SequenceMatcher(None, body, clean(previous.get("caption")).casefold()).ratio() >= .82:
            return ""
    return text


def submit(row, text, now, persist, session=requests):
    if row.get("threads_attempt_at") or row.get("id") in QUARANTINE or not enabled() or not text or len(text)>500 or not pending_platform(row, "threads"):
        return
    row.update(threads_attempt_at=now.isoformat(),direct_threads_status="submitting")
    persist()
    try:
        result = request(session, "POST", "/me/threads", data={
            "media_type":"TEXT", "auto_publish_text":"true", "text":text})
        identifier = str(result.get("id") or "")
        if not identifier.isdigit():
            raise ValueError("Missing ID")
        row.update(direct_threads_id=identifier,direct_threads_status="accepted")
        refresh(row, now, session)
    except (requests.RequestException, ValueError, TypeError, AttributeError) as exc:
        row.update(direct_threads_status="check_required",direct_threads_error=type(exc).__name__)
    persist()

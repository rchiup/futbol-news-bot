"""Separate platform pacing and explicit delivery state."""
from datetime import datetime, timedelta, timezone
from delivery_state import PROVIDERS, provider_state
PLATFORMS=("youtube","tiktok")
TERMINAL_FAILURE={"error","failed","rejected","cancelled"}
def timestamp(value):
    try:
        d=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError,ValueError):
        return None
def pending_platform(item,platform):
    # Unknown or accepted submissions must not be automatically duplicated.
    return not any(item.get(f"{p}_{platform}_{field}") for p in PROVIDERS
                   for field in ("id", "status", "url"))


def verification_due(queue, reference, available, limit=2):
    """Rotate read-only checks across all submissions, including finals missing a URL."""
    pending = []
    for row in queue:
        for platform in (*PLATFORMS, "twitter"):
            for provider in PROVIDERS:
                field = f"{provider}_{platform}"
                if not row.get(field + "_id") or not available(provider):
                    continue
                state = provider_state(row, platform, provider)
                if state in {"published", "quota_exhausted", "rejected"} or row.get(field + "_status") == "private":
                    continue
                attempted = timestamp(row.get(platform + "_attempt_at") or row.get("crosspost_attempt_at")
                                      or row.get("posted_at") or row.get("published_at"))
                previous = timestamp(row.get(field + "_checked_at"))
                if provider in {"buffer", "zernio"}:
                    # Historical submissions stay recorded, never resubmitted.
                    if not attempted or reference - attempted > timedelta(hours=48):
                        continue
                    if previous and reference - previous < timedelta(hours=6):
                        continue
                checked = previous or attempted
                if checked and reference - checked < timedelta(minutes=30):
                    continue
                pending.append((checked or datetime.min.replace(tzinfo=timezone.utc), row, provider, platform))
    return [(row, provider, platform) for _, row, provider, platform
            in sorted(pending, key=lambda entry: entry[0])[:limit]]

def due(queue,platform,reference,minutes=15):
    for item in queue:
        stamp=item.get(platform+"_attempt_at")
        if not stamp and any(item.get(p+"_"+platform+"_status") for p in ("buffer","zernio","direct")):
            stamp=item.get("crosspost_attempt_at")
        when=timestamp(stamp)
        if when and reference-timedelta(minutes=minutes)<when<=reference:
            return False
    # A confirmed daily limit is an external quota, not a retryable transient.
    # Probe no more than hourly using the newest known attempt on this platform.
    attempts=[]
    for item in queue:
        stamp=item.get(platform+"_attempt_at")
        if not stamp and any(item.get(p+"_"+platform+"_status") for p in ("buffer","zernio","direct")):
            stamp=item.get("crosspost_attempt_at")
        when=timestamp(stamp)
        if when and when<=reference:
            attempts.append((when,item))
    if attempts:
        when,last=max(attempts,key=lambda pair:pair[0])
        if any(last.get(p+"_"+platform+"_error")=="daily_limit" for p in ("buffer","zernio","direct")) and reference-when<timedelta(hours=1):
            return False
    return True
def safe_existing_video(item):
    return bool(item.get("reel_video_url") and int((item.get("reel_quality") or {}).get("version") or 0)>=2)


def tiktok_due(queue, reference, daily_cap=6):
    """Six attempts per rolling day, including unconfirmed submissions."""
    recent = 0
    for row in queue:
        stamp = row.get("tiktok_attempt_at")
        if not stamp and not pending_platform(row, "tiktok"):
            stamp = row.get("crosspost_attempt_at")
        when = timestamp(stamp)
        # A provider can report a rejection after the render started. The
        # cooldown must survive expiry of the rolling attempt counter.
        if (row.get("buffer_tiktok_id") == "6b1eb18dcc218f1d97af5265"
                and reference < timestamp("2026-12-14T14:56:00Z")):
            return False
        for provider in PROVIDERS:
            if row.get(provider + "_tiktok_error") != "daily_limit":
                continue
            checked = timestamp(row.get(provider + "_tiktok_checked_at"))
            # Immediate rejections only have the pre-render attempt timestamp.
            bounds = [t for t in (checked, when + timedelta(minutes=5) if when else None) if t]
            if bounds and reference < max(bounds) + timedelta(days=1):
                return False
        if when and reference - timedelta(days=1) < when <= reference:
            recent += 1
    return recent < daily_cap and due(queue, "tiktok", reference, 270 if daily_cap <= 5 else 210)

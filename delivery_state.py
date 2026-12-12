"""Canonical, per-platform delivery state derived from the editorial queue.

Each platform is an independent channel. Provider-specific statuses
(Meta, direct YouTube API, Buffer, Zernio) are normalised to one lifecycle:

    queued -> rendering -> ready -> sending -> accepted -> processing -> published
                                         \\-> rejected | quota_exhausted | verify_pending

"published" requires platform evidence (an Instagram media id, or a final
provider status *and* a public URL). A provider acknowledging a request is
"accepted", never "published". Uncertain submissions are "verify_pending"
and must be checked, not resent.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

PLATFORMS = ("instagram", "tiktok", "youtube", "facebook", "twitter", "threads")
PROVIDERS = ("direct", "zernio", "buffer")  # direct = official YouTube Data API upload
LIFECYCLE = ("queued", "rendering", "ready", "sending", "accepted", "processing",
             "published", "rejected", "verify_pending", "quota_exhausted", "not_attempted")

_SENDING = {"submitting", "sending", "uploading"}
_ACCEPTED = {"accepted", "scheduled", "pending", "buffer"}
_PROCESSING = {"processing", "publishing", "in_progress"}
_FINAL_OK = {"published", "sent", "live", "success"}
_REJECTED = {"error", "failed", "rejected", "cancelled"}
_QUOTA = {"daily_limit", "monthly_limit", "rate_limit", "quota"}


def provider_state(row: dict, platform: str, provider: str) -> str | None:
    status = str(row.get(f"{provider}_{platform}_status") or "").lower()
    if not status:
        return "verify_pending" if row.get(f"{provider}_{platform}_id") or row.get(f"{provider}_{platform}_url") else None
    url = row.get(f"{provider}_{platform}_url")
    error = str(row.get(f"{provider}_{platform}_error") or "").lower()
    if status in _FINAL_OK:
        # The intermediary says done; without a public URL it is unconfirmed.
        return "published" if url else "verify_pending"
    if status in _REJECTED:
        return "quota_exhausted" if error in _QUOTA else "rejected"
    if status == "check_required":
        return "verify_pending"
    if status in _SENDING:
        return "sending"
    if status in _PROCESSING:
        return "processing"
    if status in _ACCEPTED:
        return "accepted"
    return "verify_pending"


_RANK = {"published": 9, "processing": 7, "accepted": 6, "sending": 5, "verify_pending": 4,
         "quota_exhausted": 3, "rejected": 2}


def platform_state(row: dict, platform: str) -> str:
    if platform == "instagram":
        if row.get("instagram_media_id"):
            return "published"
        if row.get("instagram_delivery") in ("sending", "verify_pending"):
            return row["instagram_delivery"]
        if row.get("status") == "publish_error":
            return "rejected"
        if row.get("status") == "draft":
            return "ready"
        if row.get("status") in ("awaiting_ai",):
            return "queued"
        return "not_attempted"
    states = [s for p in PROVIDERS if (s := provider_state(row, platform, p))]
    if not states:
        return "not_attempted"
    # A story counts once per platform: the most advanced provider outcome wins.
    return max(states, key=lambda s: _RANK.get(s, 0))


def public_url(row: dict, platform: str) -> str | None:
    if platform == "instagram":
        return None  # permalink needs an extra Graph call; media id is the evidence
    for provider in PROVIDERS:
        url = row.get(f"{provider}_{platform}_url")
        if url:
            return str(url)
    return None


def summarize(rows: list[dict]) -> dict:
    out = {}
    for platform in PLATFORMS:
        counts = collections.Counter(platform_state(r, platform) for r in rows)
        out[platform] = {state: counts.get(state, 0) for state in LIFECYCLE if counts.get(state)}
    return out


def markdown(rows: list[dict]) -> str:
    summary = summarize(rows)
    lines = ["## Delivery dashboard (confirmed = platform id/URL, not provider ack)", "",
             "| Platform | Published (confirmed) | Accepted/processing | Verify pending | Rejected | Quota |",
             "|---|---:|---:|---:|---:|---:|"]
    for platform, c in summary.items():
        lines.append(f"| {platform} | {c.get('published', 0)} | {c.get('accepted', 0) + c.get('processing', 0) + c.get('sending', 0)} | "
                     f"{c.get('verify_pending', 0)} | {c.get('rejected', 0)} | {c.get('quota_exhausted', 0)} |")
    states = collections.Counter(r.get("status", "unknown") for r in rows)
    lines += ["", "### Editorial queue states"] + [f"- {k}: {v}" for k, v in states.most_common()]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "data" / "queue.json"
    rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    print(markdown(rows))

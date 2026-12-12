"""Owner-authenticated editorial decisions, independent per platform."""
import os
import re
from datetime import datetime, timedelta, timezone
import requests

PLATFORMS = ("instagram", "youtube", "tiktok", "facebook", "twitter", "threads")
COMMAND = re.compile(r"^EDITOR (approve|reject) (instagram|youtube|tiktok|facebook|twitter|threads|all) ([A-Za-z0-9_-]{1,100})$")
REPO = "rchiup/futbol-news-bot"
OWNER = "rchiup"

def enabled():
    return os.getenv("EDITOR_APPROVAL_ENABLED", "").lower() == "true"

def dt(value):
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result if result.tzinfo else result.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None

def apply(queue, issues):
    by_id = {str(row.get("id")): row for row in queue}
    for issue in sorted(issues, key=lambda x: int(x.get("number", 0))):
        if issue.get("pull_request") or (issue.get("user") or {}).get("login", "").lower() != OWNER:
            continue
        match = COMMAND.fullmatch(str(issue.get("title", "")))
        if not match:
            continue
        action, platform, identifier = match.groups()
        row = by_id.get(identifier)
        if row is None:
            continue
        decisions = row.setdefault("editor_decisions", {})
        for p in PLATFORMS if platform == "all" else (platform,):
            if issue["number"] > (decisions.get(p) or {}).get("issue", 0):
                decisions[p] = {"action": action, "issue": issue["number"]}

def sync(queue, reference, session=requests):
    if not enabled():
        return True
    token = os.getenv("EDITOR_GITHUB_TOKEN", "")
    if not token:
        print("[APPROVAL] Missing GitHub token; holding publications")
        return False
    try:
        issues = []
        for page in range(1, 21):
            response = session.get("https://api.github.com/repos/"+REPO+"/issues",
                headers={"Authorization": "Bearer "+token, "Accept": "application/vnd.github+json"},
                params={"state":"all", "creator":OWNER, "since":(reference-timedelta(days=3)).isoformat(), "per_page":100,"page":page},timeout=15)
            response.raise_for_status()
            rows = response.json()
            if not isinstance(rows,list):
                raise ValueError("Invalid issue response")
            issues.extend(rows)
            if len(rows)<100:
                break
        else:
            raise ValueError("Too many editorial commands")
        apply(queue, issues)
        for row in queue:
            if row.get("status") in ("draft","published","crossposted_only") and not row.get("editor_ready_at"):
                row["editor_ready_at"] = reference.isoformat()
        print("[APPROVAL] Owner decisions synchronized")
        return True
    except (requests.RequestException, ValueError, TypeError, KeyError):
        print("[APPROVAL] Sync unavailable; holding publications to respect rejects")
        return False

def action(row, platform):
    return (row.get("editor_decisions",{}).get(platform) or {}).get("action")

def approved(row, platforms=PLATFORMS):
    return enabled() and any(action(row,p)=="approve" for p in platforms)

def allowed(row, platform, reference, synced=True):
    if not enabled():
        return True
    if not synced or action(row,platform)=="reject":
        return False
    if action(row,platform)=="approve":
        return True
    if row.get("fixture_final") and row.get("match_result"):
        return True  # Verified final scores are time-sensitive; explicit rejects still win.
    ready = dt(row.get("editor_ready_at"))
    return bool(ready and reference-ready >= timedelta(hours=1))

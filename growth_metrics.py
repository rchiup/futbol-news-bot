"""Read-only growth analytics: Instagram media insights at 1/6/24/48/72 h.

Joins each published post with its editorial features (format, sport, hook
variant, photo vs typographic, posting hour, Chile relevance, tag) and
derives evidence for the content strategy. Missing metrics stay ``None``;
they are never reported as zero. No conclusions below MIN_SAMPLE posts.
"""
from __future__ import annotations

import json
import os
import re
import statistics
from urllib.parse import parse_qs, urlsplit
import social_learning as learning
import delivery_state
import youtube_direct
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from insights_probe import safe_get

ROOT = Path(__file__).resolve().parent
METRICS = ROOT / "data" / "metrics.json"
REPORT = ROOT / "data" / "growth_report.json"
CHECKPOINTS_H = (1, 6, 24, 48, 72)
MEDIA_FIELDS = ("views", "reach", "shares", "saved", "likes", "comments", "follows")
MAX_CALLS_PER_RUN = int(os.getenv("METRICS_MAX_CALLS", "40"))
MIN_SAMPLE = 20
TZ = ZoneInfo("America/Santiago")
CHILE = re.compile(r"\b(?:chile|chilen\w*|la roja|colo[- ]colo|universidad de chile|la u\b|católica|alexis|vidal|"
                   r"jarry|tabilo|gar[ií]n|barrios|bravo|medel|brereton|osorio|assadi)\b", re.I)


def _dt(raw):
    try:
        d = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def load(path=METRICS):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.setdefault("followers", [])
    data.setdefault("media", {})
    return data


def save(data, path=METRICS):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def due_checkpoints(posted_at, captured, now):
    age_h = (now - posted_at).total_seconds() / 3600
    return [c for c in CHECKPOINTS_H if age_h >= c and f"{c}h" not in captured]


def parse_media_insights(reply):
    out = {k: None for k in (*MEDIA_FIELDS, "ig_reels_avg_watch_time")}
    if not reply.get("ok"):
        return out, reply.get("status", "denied")
    for row in reply["data"].get("data", []) if isinstance(reply["data"].get("data"), list) else []:
        name = row.get("name")
        if name not in out:
            continue
        total = row.get("total_value")
        if isinstance(total, dict) and isinstance(total.get("value"), (int, float)):
            out[name] = total["value"]
        elif isinstance(row.get("values"), list) and row["values"] and isinstance(row["values"][-1].get("value"), (int, float)):
            out[name] = row["values"][-1]["value"]
    return out, "ok"


def collect(queue, session=requests, now=None, env=None, path=METRICS):
    env = os.environ if env is None else env
    now = now or datetime.now(timezone.utc)
    token, ig = env.get("IG_ACCESS_TOKEN", "").strip(), env.get("IG_USER_ID", "").strip()
    data = load(path)
    if not token or not ig:
        data["last_run"] = {"at": now.isoformat(), "status": "missing_secrets"}
        save(data, path)
        return data
    root = f"https://graph.facebook.com/{env.get('META_GRAPH_VERSION', 'v27.0')}"
    calls = 0
    last = _dt(data["followers"][-1]["at"]) if data["followers"] else None
    if not last or now - last >= timedelta(hours=1):
        profile = safe_get(session, root, ig, token, {"fields": "username,followers_count,media_count"})
        calls += 1
        if profile.get("ok") and str(profile["data"].get("username", "")).lower() == "chaofelicevich":
            data["followers"].append({"at": now.isoformat(), "instagram": profile["data"].get("followers_count")})
            data["followers"] = data["followers"][-24 * 120:]
    posted = sorted((r for r in queue if r.get("instagram_media_id") and _dt(r.get("posted_at"))),
                    key=lambda r: r["posted_at"])
    newest_first = list(reversed(posted))
    repairs = 0
    for row in newest_first:
        if calls >= MAX_CALLS_PER_RUN:
            break
        when = _dt(row["posted_at"])
        if now - when > timedelta(hours=96):
            continue
        existing = data["media"].get(str(row["instagram_media_id"]), {"story_id": row.get("id"), "checkpoints": {}})
        todo = due_checkpoints(when, existing["checkpoints"], now)
        reel = row.get("publish_format") == "reel"
        cps = existing["checkpoints"]
        repair = (not todo and reel and repairs < 2 and "recovery" not in existing
                  and any(v.get("status") == "denied" for v in cps.values())
                  and not any(v.get("status") == "ok" for v in cps.values()))
        if not todo and not repair:
            continue
        entry = data["media"].setdefault(str(row["instagram_media_id"]), existing)
        # An unsupported field invalidates the entire Graph request.
        queries = ["views,reach,shares,saved,likes,comments", "views,reach", "views"] if reel else [",".join(MEDIA_FIELDS), "views,reach,shares,saved,likes,comments", "views"]
        if reel and row.get("ig_audio"):
            queries.insert(0, queries[0] + ",ig_reels_avg_watch_time")
        for fields in queries:
            reply = safe_get(session, root, f"{row['instagram_media_id']}/insights", token,
                             {"metric": fields})
            calls += 1
            if reply.get("ok") or reply.get("meta_code") != 100 or calls >= MAX_CALLS_PER_RUN:
                break
        values, status = parse_media_insights(reply)
        if status == "ok" and values["views"] is None:
            status = "unavailable"
        age = round((now - when).total_seconds() / 3600, 2)
        snap = {"at": now.isoformat(), "age_h": age, "status": status, **values,
                "fields": fields, "meta_code": reply.get("meta_code")}
        if status == "ok":
            learning.remember(data, "instagram", row["instagram_media_id"], row, snap, now, age)
        if repair:
            repairs += 1
            entry["recovery"] = snap
            continue
        # Only the latest due checkpoint gets the reading; earlier ones that
        # were not observed in time are marked missed, never back-filled.
        for c in todo[:-1]:
            entry["checkpoints"][f"{c}h"] = {"at": now.isoformat(), "age_h": age, "status": "missed"}
        entry["checkpoints"][f"{todo[-1]}h"] = snap
    data["last_run"] = {"at": now.isoformat(), "status": "ok", "api_calls": calls}
    save(data, path)
    return data


# ------------------------------------------------------------- analysis ----

def collect_shorts(queue, data, now, session=requests):
    """One read-only batch every six hours, using the existing YouTube authorization."""
    if not youtube_direct.configured():
        return
    recent = data.setdefault("youtube", {})
    checked = _dt(recent.get("checked_at"))
    if checked and now - checked < timedelta(hours=6):
        return
    stories = {r["id"]: r for r in queue if r.get("id")}
    ids = {}
    for row in reversed(queue):
        if delivery_state.platform_state(row, "youtube") != "published":
            continue
        url = urlsplit(delivery_state.public_url(row, "youtube") or "")
        if url.hostname not in ("youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com"):
            continue
        video_id = (parse_qs(url.query).get("v") or [url.path.rsplit("/", 1)[-1]])[0]
        if re.fullmatch(r"[\w-]{11}", video_id):
            ids[video_id] = row["id"]
        if len(ids) >= 50:
            break
    if not ids:
        return
    recent["checked_at"] = now.isoformat()
    try:
        token = youtube_direct.access_token(session)
        response = session.get(youtube_direct.API + "/youtube/v3/videos",
                               params={"part": "statistics,snippet", "fields": "items(id,snippet/publishedAt,statistics)", "id": ",".join(ids)},
                               headers={"Authorization": "Bearer " + token}, timeout=15)
        response.raise_for_status()
        entries = {}
        for video in response.json()["items"]:
            if video.get("id") not in ids:
                continue
            stats = video.get("statistics") or {}
            entries[video["id"]] = {"story_id": ids[video["id"]], **{
                field: int(stats[key]) if str(stats.get(key, "")).isdigit() else None
                for field, key in (("views", "viewCount"), ("likes", "likeCount"), ("comments", "commentCount"))}}
            posted = _dt((video.get("snippet") or {}).get("publishedAt"))
            if posted:
                snapshot = entries[video["id"]]
                learning.remember(data, "youtube", video["id"], stories[snapshot["story_id"]],
                                  snapshot, now, (now-posted).total_seconds()/3600)
        recent.update(status="ok", observed_at=now.isoformat(), media=entries)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        recent["status"] = "unavailable"


def features(row):
    text = " ".join(str(row.get(k) or "") for k in ("headline", "title", "caption"))
    when = _dt(row.get("posted_at"))
    return {
        "format": row.get("publish_format") or "image",
        "team": next((club for club in ("Boca", "River", "Colo Colo", "Universidad de Chile", "Universidad Católica", "Barcelona", "Real Madrid", "Manchester United", "Manchester City", "Arsenal", "Liverpool", "PSG") if re.search(r"\b" + club.replace(" ", "[ -]") + r"\b", text, re.I)), "otros"),
        "headline_style": "pregunta" if "?" in str(row.get("headline")) else ("cifra" if re.search(r"\d", str(row.get("headline"))) else "declarativo"),
        "layout": row.get("ig_variant") or row.get("publish_format") or "image",
        "subject": row.get("visual_subject") or "sin identificar",
        "category": row.get("category") or "sin categoría",
        "duration": str(int((row.get("reel_quality") or {}).get("duration") or 0) // 10 * 10) + "s" if row.get("reel_quality") else "sin datos",
        "sport": (row.get("sport") or "FUTBOL").upper(),
        "script": row.get("script_version") or "anterior",
        "hook": row.get("video_hook_variant") or ("headline_hook" if row.get("publish_format") == "reel" else "n/a"),
        "visual": "photo" if row.get("photo_used") else ("scorecard" if row.get("match_result") else "typographic"),
        "hour_block": f"{(when.astimezone(TZ).hour // 3) * 3:02d}h" if when else "?",
        "chile": "chile" if CHILE.search(text) else "internacional",
    }


def best_snapshot(entry, prefer="24h"):
    cps = entry.get("checkpoints", {})
    for key in (prefer, "72h", "6h", "1h"):
        snap = cps.get(key)
        if snap and snap.get("status") == "ok" and snap.get("views") is not None:
            return snap
    return None


def report(queue, metrics, now=None):
    now = now or datetime.now(timezone.utc)
    by_story = {r.get("id"): r for r in queue}
    rows = []
    for media_id, entry in metrics.get("media", {}).items():
        story = by_story.get(entry.get("story_id"))
        snap = entry.get("checkpoints", {}).get("24h", {})
        if (not story or snap.get("status") != "ok" or snap.get("views") is None
                or not 24 <= snap.get("age_h", 0) <= 30):
            continue
        rows.append({"media_id": media_id, "story_id": story.get("id"), "headline": story.get("headline") or story.get("title"),
                     **features(story), **{k: snap.get(k) for k in MEDIA_FIELDS}})
    groups = {}
    for dim in ("headline_style", "team", "layout", "format", "sport", "script", "hook", "visual", "hour_block", "chile", "subject", "category", "duration"):
        buckets = {}
        for r in rows:
            buckets.setdefault(r[dim], []).append(r)
        groups[dim] = {
            k: {"n": len(v),
                "views_median": statistics.median([x["views"] for x in v if x["views"] is not None]) if any(x["views"] is not None for x in v) else None,
                "reach_median": statistics.median([x["reach"] for x in v if x["reach"] is not None]) if any(x["reach"] is not None for x in v) else None,
                "shares_total": sum(x["shares"] or 0 for x in v) if any(x["shares"] is not None for x in v) else None,
                "saved_total": sum(x["saved"] or 0 for x in v) if any(x["saved"] is not None for x in v) else None,
                "follows_total": sum(x["follows"] or 0 for x in v) if any(x["follows"] is not None for x in v) else None,
                "conclusive": sum(x["reach"] is not None for x in v) >= MIN_SAMPLE}
            for k, v in buckets.items()}
    out = {"generated_at": now.isoformat(), "window": "24-30h", "posts_with_metrics": len(rows), "min_sample": MIN_SAMPLE,
           "ig_audio_trial": learning.audio_trial(metrics, now),
           "groups": groups,
           "top": sorted(rows, key=lambda r: r["views"] or 0, reverse=True)[:10],
           "bottom": sorted(rows, key=lambda r: r["views"] or 0)[:10],
           "suggested_reel_share": suggest_reel_share(groups.get("format", {}))}
    return out


def suggest_reel_share(fmt, current=0.8):
    """Move the Reel share in 5-point steps only with >= MIN_SAMPLE posts per arm."""
    reel, image = fmt.get("reel"), fmt.get("image")
    if not reel or not image or not (reel["conclusive"] and image["conclusive"]):
        return None
    if not reel["reach_median"] or not image["reach_median"]:
        return None
    ratio = reel["reach_median"] / image["reach_median"]
    if ratio > 1.15:
        return round(min(0.9, current + 0.05), 2)
    if ratio < 0.85:
        return round(max(0.5, current - 0.05), 2)
    return current


if __name__ == "__main__":
    queue = json.loads((ROOT / "data" / "queue.json").read_text(encoding="utf-8"))
    data = collect(queue)
    collect_shorts(queue, data, datetime.now(timezone.utc))
    result = report(queue, data)
    import early_views
    result["instagram_early"] = early_views.evaluate(data, datetime.now(timezone.utc))
    from newsroom_feed import stories
    result["stories"] = stories(queue)
    external = learning.read(ROOT / "data/social_samples.json", {})
    learning.label_external(queue, external)
    import youtube_clock
    result["youtube_clock"] = youtube_clock.clock(list(
        youtube_clock.observations(data, datetime.now(timezone.utc)).values()))
    result["weekly"] = learning.weekly(data, datetime.now(timezone.utc), external,
                                       learning.read(youtube_clock.HISTORY, {}))
    from platform_strategy import search_plan
    result["sem"] = search_plan(queue, result["weekly"])
    save(data)
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(data.get("last_run")))

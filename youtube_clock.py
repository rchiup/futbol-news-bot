"""Learn which hours work for YouTube Shorts and pace the uploads accordingly.

Each two-hour block of the Chilean day gets a shrunken mean of log-views from
first observations at 48-72 hours. The clock only changes the pace when it
predicts the newest quarter of videos better than ignoring the hour. Otherwise
the bot keeps its fixed gap. One daily upload rotates through the weaker blocks,
so the estimate can change if the audience does.
"""
from datetime import datetime, timedelta
from math import expm1, log1p
from pathlib import Path

import delivery_scheduler
import social_learning as learning

HISTORY = Path(__file__).resolve().parent / "data" / "youtube_history.json"
BLOCKS = tuple(range(0, 24, 2))
MIN_VIDEOS = 60
DAILY_CAP = 6
STRONG_GAP = 150  # Minutes between uploads in a strong block.
SHRINK = 4


def block(moment):
    return moment.astimezone(learning.CL).hour // 2 * 2


def posted_at(row):
    return datetime.fromisoformat(row["at"]) - timedelta(hours=row["age_h"])


def observations(data, now, history=None):
    """Live observations win over the reconstructed December history."""
    history = learning.read(HISTORY, {}) if history is None else history
    merged = {**history, **((data or {}).get("observations") or {})}
    return {k: r for k, r in merged.items()
            if learning.valid(r, now) and r.get("platform") == "youtube"}


def estimate(rows):
    """Mean log-views per block, borrowing from neighbours and the overall mean."""
    values = [(block(posted_at(r)), log1p(r["views"])) for r in rows]
    base = sum(v for _, v in values) / len(values)
    effects = {}
    for b in BLOCKS:
        total, weight = SHRINK * base, SHRINK
        for other, v in values:
            w = {0: 1, 2: .25, 22: .25}.get((other - b) % 24, 0)
            total, weight = total + w * v, weight + w
        effects[b] = total / weight - base
    return base, effects


def clock(rows):
    rows = sorted(rows, key=posted_at)
    result = {"active": False, "n": len(rows), "strong": []}
    if len(rows) < MIN_VIDEOS:
        return result
    cut = len(rows) * 3 // 4
    base, effects = estimate(rows[:cut])
    test = [(block(posted_at(r)), log1p(r["views"])) for r in rows[cut:]]
    baseline = sum((v - base) ** 2 for _, v in test) / len(test)
    error = sum((v - base - effects[b]) ** 2 for b, v in test) / len(test)
    base, effects = estimate(rows)
    strong = [b for b in BLOCKS if effects[b] > 0]
    result.update(baseline=round(baseline, 3), error=round(error, 3), strong=strong,
                  typical_views={f"{b:02d}h": round(expm1(base + effects[b])) for b in BLOCKS},
                  active=error < .9 * baseline and 3 <= len(strong) <= 9)
    return result


def adjusted(rows):
    """Remove the hour effect so a topic is not judged by when it was uploaded."""
    if len(rows) < MIN_VIDEOS:
        return rows
    blocks = {}
    for r in rows:
        blocks.setdefault(block(posted_at(r)), []).append(log1p(r["views"]))
    base = sum(map(sum, blocks.values())) / len(rows)
    offset = {b: (sum(v) - len(v) * base) / (len(v) + 1) for b, v in blocks.items()}
    return [{**r, "views": max(0, round(expm1(log1p(r["views"]) - offset[block(posted_at(r))])))}
            for r in rows]


def due(queue, now, model, fallback=240):
    if not model.get("active"):
        return delivery_scheduler.due(queue, "youtube", now, fallback)
    if not delivery_scheduler.due(queue, "youtube", now, STRONG_GAP):
        return False
    sent = [t for r in queue if (t := delivery_scheduler.timestamp(r.get("youtube_attempt_at"))) and t <= now]
    if sum(now - t < timedelta(days=1) for t in sent) >= DAILY_CAP:
        return False
    current = block(now)
    if current in model["strong"]:
        return True
    weak = [b for b in BLOCKS if b not in model["strong"]]
    today = now.astimezone(learning.CL).date()
    # A stride of 5 is coprime with every possible count but 5, which uses 2.
    turn = weak[today.toordinal() * (2 if len(weak) == 5 else 5) % len(weak)]
    return current == turn and not any(
        t.astimezone(learning.CL).date() == today and block(t) in weak for t in sent)

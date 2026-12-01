"""Instagram format allocation: Reels are the growth format, statics where they read better.

Replaces the old hard lock of "one Reel every 30 minutes", which capped
Reels at 14% of output (59/411 posts by 2026-12-01) against an 80% target.

Rules (deterministic, no LLM):
- Scoreboards, tables, fixtures and brackets stay static: they are read, not watched.
- Everything else becomes a Reel when it has at least two narration beats,
  unless the rolling 24h Reel share is already above target and the story
  is not a video-priority topic.
- A short minimum gap between Reels protects Meta's video processing queue.
- The target share is configurable (REEL_TARGET_SHARE) so it can evolve
  with real metrics instead of staying fixed at 80/20.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta

STATIC_HINTS = re.compile(
    r"\b(?:tabla de posiciones|clasificaci[oó]n|standings|fixture|calendario|"
    r"llave|cuadro|bracket|goleadores|top scorers)\b", re.I)

VIDEO_PRIORITY = re.compile(
    r"\b(?:pol[eé]mic\w*|VAR|penal\w*|expuls\w*|esc[aá]ndalo|fichaje|traspaso|ficha|"
    r"renueva|lesi[oó]n|lesionad\w*|baja|eliminad\w*|elimina|campe[oó]n\w*|t[ií]tulo|"
    r"final|sorpresa|batacazo|cl[aá]sico|rival\w*|declaraci\w*|responde|critica|"
    r"messi|cristiano|ronaldo|mbapp[eé]|haaland|yamal|vinicius|"
    r"real madrid|barcelona|manchester united|man utd|"
    r"alexis|vidal|la roja|selecci[oó]n chilena|colo[- ]colo|universidad de chile|"
    r"jarry|tabilo|garin|garín|barrios)\b", re.I)


def _when(raw):
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def target_share(env=None) -> float:
    env = os.environ if env is None else env
    if env.get("ADAPTIVE_MIX", "").lower() == "true":
        # Evidence-based share from growth_metrics (None until >=20 posts per arm).
        try:
            import json
            from pathlib import Path
            report = json.loads((Path(__file__).resolve().parent / "data" / "growth_report.json").read_text(encoding="utf-8"))
            if isinstance(report.get("suggested_reel_share"), (int, float)):
                return max(0.5, min(0.9, float(report["suggested_reel_share"])))
        except (OSError, ValueError):
            pass
    try:
        return max(0.0, min(1.0, float(env.get("REEL_TARGET_SHARE", "0.8"))))
    except ValueError:
        return 0.8


def rolling_mix(queue, reference, hours=24):
    start = reference - timedelta(hours=hours)
    reels = images = 0
    for row in queue:
        if not row.get("instagram_media_id"):
            continue
        when = _when(row.get("posted_at"))
        if not when or not start < when <= reference:
            continue
        if row.get("publish_format") == "reel":
            reels += 1
        else:
            images += 1
    return reels, images


def last_reel_at(queue):
    times = [_when(r.get("format_attempt_at") or r.get("posted_at"))
             for r in queue if r.get("publish_format") == "reel"]
    times = [t for t in times if t]
    return max(times) if times else None


def is_static_story(item) -> bool:
    text = " ".join(str(item.get(k) or "") for k in ("headline", "title"))
    return bool(item.get("match_result") or item.get("scorecard_type") or STATIC_HINTS.search(text))


def is_video_priority(item) -> bool:
    text = " ".join(str(item.get(k) or "") for k in ("headline", "title", "caption"))
    return bool(VIDEO_PRIORITY.search(text))


def choose(item, queue, reference, narration_beats, env=None, min_gap_minutes=None) -> tuple[str, str]:
    """Return (format, reason). format is 'reel' or 'image'."""
    env = os.environ if env is None else env
    if env.get("ENABLE_REELS", "").lower() != "true":
        return "image", "reels_disabled"
    if is_static_story(item):
        return "image", "static_story"
    if narration_beats < 2:
        return "image", "insufficient_narration"
    gap = int(env.get("REEL_MIN_GAP_MINUTES", "8")) if min_gap_minutes is None else min_gap_minutes
    last = last_reel_at(queue)
    if last and reference - last < timedelta(minutes=gap):
        return "image" if not is_video_priority(item) else "wait", "reel_gap"
    reels, images = rolling_mix(queue, reference)
    total = reels + images
    share = reels / total if total else 0.0
    if is_video_priority(item):
        return "reel", "video_priority"
    if share < target_share(env):
        return "reel", f"below_target_{share:.2f}"
    return "image", f"above_target_{share:.2f}"

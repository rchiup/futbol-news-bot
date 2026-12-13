"""Reconcile only the two verified Dec 13 uploads. Never replay unknown submissions."""
from datetime import datetime, timezone
import os

import buffer_publish
import editor_approval
import publish_cooldowns as cooldown

RIVER = "966b17d933742e4ec4ad"
ARSENAL = "5025f7b567c51a44506c"
CHANNEL = "6b062ce18541f09ecb948793"
RIVER_ASSET = "https://res.cloudinary.com/dwnghjkvr/video/upload/v1797180587/football-news-bot/reels/966b17d933742e4ec4ad-fb779dde98fd.mp4"


def reconcile(queue, now, synced, persist):
    for row in queue:
        if row.get("id") not in (RIVER, ARSENAL) or row.get("buffer_youtube_status") != "check_required":
            continue
        if any(row.get(p + "_youtube_" + k) for p in ("direct", "zernio", "buffer")
               for k in ("id", "url")) or row.get("direct_youtube_status") or row.get("zernio_youtube_status"):
            continue
        if row["id"] == ARSENAL:
            row.update(direct_youtube_id="A1Jsg02o-IE", direct_youtube_status="processing",
                       direct_youtube_privacy="public", direct_youtube_url="https://www.youtube.com/watch?v=A1Jsg02o-IE",
                       youtube_recovered_via="windsor")
            persist()
            continue
        # Buffer inventory verified empty for this exact attempt. Time-box recovery.
        if not (datetime(2026, 12, 13, 17, 59, tzinfo=timezone.utc) <= now <
                datetime(2026, 12, 13, 19, 20, tzinfo=timezone.utc)):
            continue
        if (row.get("youtube_recovery_started") or row.get("quality_hold") or row.get("duplicate_of")
                or row.get("youtube_attempt_at") != "2026-12-13T16:49:08.259665+00:00"
                or row.get("reel_video_url") != RIVER_ASSET or row.get("photo_used")
                or os.getenv("BUFFER_YOUTUBE_CHANNEL_ID") != CHANNEL
                or not editor_approval.allowed(row, "youtube", now, synced)
                or not buffer_publish.configured() or not cooldown.available("buffer", now)
                or not cooldown.available("youtube_capacity", now)):
            continue
        if not buffer_publish.network_has_capacity("youtube", strict=True):
            cooldown.defer("youtube_capacity", minutes=30)
            continue
        row["youtube_recovery_started"] = now.isoformat()
        row["youtube_attempt_at"] = now.isoformat()
        row.pop("buffer_youtube_status")
        persist()
        try:
            buffer_publish.buffer_youtube(row, RIVER_ASSET,
                "River perdió los primeros cuatro partidos y dio la vuelta tras los penales ante Rosario Central. "
                "¿Este título salva el año?\n\nFuente: Olé Argentina\n#RiverPlate #Clausura #Shorts", persist=persist)
        finally:
            row.setdefault("buffer_youtube_status", "check_required")
            persist()

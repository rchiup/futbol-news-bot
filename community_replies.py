"""Narrow public replies on our own posts. Never store commenters or their text."""
import os
import re
from datetime import timedelta

import requests
from delivery_scheduler import timestamp
from insights_probe import safe_get
from publisher import instagram_api_settings, verify_instagram_account
from platform_strategy import SENSITIVE


def answer(row, text):
    if row.get("quality_hold") or SENSITIVE.search(str(row.get("headline"))+" "+str(row.get("caption"))):
        return ""
    question = " ".join(text.lower().split()).strip("¿?!. ")
    if question in {"fuente", "cuál es la fuente", "cual es la fuente", "de dónde salió"}:
        name = str(row.get("source") or "")
        if re.fullmatch(r"[\w .áéíóúñ-]{2,42}", name):
            return f"La fuente de esta publicación es {name}."
    if row.get("archive_era") and question in {"qué año", "en qué año", "cuándo fue", "cuando fue"}:
        return "Es una historia de archivo de " + row["archive_era"] + "."
    if row.get("fixture_final") and question in {"cómo terminó","como terminó","resultado","cuánto salieron"}:
        return "Resultado según ESPN. " + row["headline"] + (" (definición por penales)" if "Se definió por penales" in row["caption"] else "")
    return ""


def run(queue, now, persist, session=requests):
    if os.getenv("IG_AUTO_REPLIES","true").lower() != "true":
        return "disabled"
    recent = sorted((r for r in queue if r.get("instagram_media_id") and timestamp(r.get("posted_at"))
                     and timedelta(0) <= now-timestamp(r["posted_at"]) < timedelta(hours=48)),
                    key=lambda r:r["posted_at"], reverse=True)
    attempts = [timestamp(r.get("reply_attempt_at")) for r in recent if r.get("reply_attempt_at")]
    if not recent or any(t and now-t < timedelta(hours=4) for t in attempts):
        return "cooldown"
    if any(timestamp(r.get("comments_checked_at")) and now-timestamp(r["comments_checked_at"]) < timedelta(minutes=30)
           for r in recent):
        return "waiting"
    row = min((r for r in recent[:8] if not r.get("reply_attempt_at")), key=lambda r:r.get("comments_checked_at",""),default=None)
    if row is None:
        return "done"
    row["comments_checked_at"] = now.isoformat()
    ig, token, _, root = instagram_api_settings()
    media = str(row["instagram_media_id"])
    if not media.isdigit():
        return "invalid_media"
    result = safe_get(session,root,media+"/comments",token,
                      {"fields":"id,text,username,timestamp,replies{id}", "limit":20})
    if not result.get("ok"):
        return "unavailable_" + str(result.get("meta_code"))
    for comment in result["data"].get("data", []):
        when = timestamp(comment.get("timestamp"))
        cid = str(comment.get("id",""))
        if (not when or not timedelta(0) <= now-when < timedelta(hours=12)
                or not cid.isdigit() or not comment.get("username")
                or comment["username"].lower() == "chaofelicevich"
                or (comment.get("replies") or {}).get("data")):
            continue
        message = answer(row,comment.get("text") or "")
        if not message:
            continue
        if str(verify_instagram_account(session=session)["id"]) != ig:
            return "wrong_account"
        row.update(reply_attempt_at=now.isoformat(),reply_status="check_required")
        persist()
        res = session.post(root+"/"+cid+"/replies", headers={"Authorization":"Bearer "+token},
                           data={"message":message}, timeout=12, allow_redirects=False)
        if res.status_code == 200 and res.json().get("id"):
            row["reply_status"] = "sent"
        persist()
        return row["reply_status"]
    return "no_match"

"""Direct YouTube upload; credentials are supplied only by Actions secrets."""
from datetime import datetime, timezone
import os
import json
import re
from urllib.parse import urlparse
import requests
import publish_cooldowns as cooldown
from platform_strategy import youtube_title

API = "https://www.googleapis.com"

def configured():
    return bool(os.getenv("YOUTUBE_TOKEN_JSON", "").strip())

def log_error(stage, exc):
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    reasons = []
    if response is not None:
        try:
            error = response.json().get("error", {})
            if isinstance(error, str):
                reasons = [error]
            elif isinstance(error, dict):
                reasons = [x.get("reason", "") for x in error.get("errors", []) if isinstance(x, dict)]
                reasons += [error.get("status", "")]
        except (ValueError, TypeError, AttributeError):
            pass
    if "invalid_grant" in reasons:
        cooldown.defer("youtube_direct", minutes=30)
        print("::warning::Renew YOUTUBE_TOKEN_JSON. Google rejected the refresh token.")
    # Only short machine-readable identifiers, never URLs, tokens or raw bodies.
    safe = [x for x in reasons if isinstance(x, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", x)]
    print("[YOUTUBE DIRECT] stage="+stage+" http="+str(status)+" reasons="+",".join(safe)+" exception="+type(exc).__name__)

def access_token(session):
    c = json.loads(os.environ["YOUTUBE_TOKEN_JSON"])
    r = session.post("https://oauth2.googleapis.com/token", data={
        "client_id": c["client_id"], "client_secret": c["client_secret"],
        "refresh_token": c["refresh_token"], "grant_type": "refresh_token"}, timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]

def submit(item, url, caption, session=requests, persist=None):
    if not configured() or not cooldown.available("youtube_direct"):
        return "not_submitted"
    if any(item.get(p+"_youtube_status") for p in ("direct","buffer","zernio")):
        return "not_submitted"
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "res.cloudinary.com":
        return "not_submitted"
    stage = "oauth_refresh"
    try:
        token = access_token(session)
        headers = {"Authorization": "Bearer " + token}
        # Upload scope permits uploads but channel identity may require readonly scope.
        # Require explicit owner confirmation of the authorized channel in workflow settings.
        if os.getenv("YOUTUBE_DIRECT_ENABLED", "").lower() != "true":
            return "not_submitted"
        stage = "video_download"
        video = session.get(url, timeout=60, stream=True)
        video.raise_for_status()
        data = bytearray()
        for chunk in video.iter_content(chunk_size=1024*1024):
            data.extend(chunk)
            if len(data)>100*1024*1024:
                raise ValueError("video too large")
        if not data:
            raise ValueError("empty video")
        title = youtube_title(item)
        metadata = {"snippet":{"title":title,"description":caption[:4900],"categoryId":"17"},
                    "status":{"privacyStatus":"public","selfDeclaredMadeForKids":False}}
        stage = "upload_init"
        start = session.post(API+"/upload/youtube/v3/videos",
            params={"uploadType":"resumable","part":"snippet,status"},
            headers={**headers,"X-Upload-Content-Type":"video/mp4","X-Upload-Content-Length":str(len(data))},
            json=metadata, timeout=30)
        cooldown.observe("youtube_direct",start)
        if start.status_code == 403:
            reasons = {e.get("reason") for e in start.json().get("error", {}).get("errors", [])}
            if reasons & {"quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded"}:
                item["youtube_attempt_at"] = datetime.now(timezone.utc).isoformat()
                item["direct_youtube_error"] = "daily_limit"
                if persist:
                    persist()
                return "deferred"
        start.raise_for_status()
        location = start.headers["Location"]
        parsed_location = urlparse(location)
        if parsed_location.scheme!="https" or parsed_location.hostname not in ("www.googleapis.com","youtube.googleapis.com"):
            raise ValueError("invalid upload endpoint")
    except Exception as exc:
        log_error(stage, exc)
        return "not_submitted"
    item["direct_youtube_status"]="submitting"
    if persist:
        persist()
    try:
        response=session.put(location, headers={**headers,"Content-Type":"video/mp4",
            "Content-Length":str(len(data))}, data=bytes(data), timeout=120)
        cooldown.observe("youtube_direct",response)
        response.raise_for_status()
        result=response.json()
        identifier=result.get("id","")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}",identifier):
            raise ValueError("missing video id")
        item["direct_youtube_id"]=identifier
        status=result.get("status",{})
        item["direct_youtube_status"]="processing"
        item["direct_youtube_privacy"]=status.get("privacyStatus","unknown")
        item["direct_youtube_url"]="https://www.youtube.com/watch?v="+identifier
        print("[YOUTUBE DIRECT] upload accepted; processing "+identifier)
    except Exception as exc:
        item["direct_youtube_status"]="check_required"
        log_error("upload_transfer", exc)
    if persist:
        persist()
    return "submitted"

def refresh(item, session=requests):
    identifier=item.get("direct_youtube_id")
    if not configured() or not cooldown.available("youtube_direct") or not identifier or item.get("direct_youtube_status") in ("failed","rejected","private") or (item.get("direct_youtube_status")=="published" and item.get("direct_youtube_url")):
        return
    try:
        token=access_token(session)
        r=session.get(API+"/youtube/v3/videos",params={"part":"status","id":identifier},
                      headers={"Authorization":"Bearer "+token},timeout=20)
        r.raise_for_status()
        rows=r.json().get("items",[])
        if not rows or rows[0].get("id") != identifier:
            return
        status=rows[0].get("status",{})
        item["direct_youtube_privacy"]=status.get("privacyStatus","unknown")
        if status.get("uploadStatus")=="processed":
            if status.get("privacyStatus") == "public":
                item["direct_youtube_url"] = "https://www.youtube.com/watch?v=" + identifier
            item["direct_youtube_status"]="published" if status.get("privacyStatus")=="public" else "private"
        elif status.get("uploadStatus") in ("failed","rejected","deleted"):
            item["direct_youtube_status"]="failed"
    except Exception as exc:
        log_error("verification", exc)

"""Direct Facebook Reels delivery; only the explicitly configured Chao page."""
import os
from urllib.parse import urlsplit
import requests

ORIGINAL_PAGE = "1610063538850706"
DIFUNDAMOS = "232722234875"
# Only switch after the owner supplies the dedicated token. /me below also
# requires Meta to have approved the new page name before any upload.
PAGE_ID = DIFUNDAMOS if os.getenv("FB_DIFUNDAMOS_TOKEN", "").strip() else ORIGINAL_PAGE

def settings():
    token = os.getenv("FB_DIFUNDAMOS_TOKEN" if PAGE_ID == DIFUNDAMOS else "FB_PAGE_ACCESS_TOKEN", "").strip()
    user = os.getenv("IG_ACCESS_TOKEN", "").strip()
    version = os.getenv("META_GRAPH_VERSION", "v27.0")
    if not version.startswith("v") or not version[1:].replace(".", "").isdigit():
        raise ValueError("Invalid Meta version")
    return token, user, "https://graph.facebook.com/" + version

class GraphError(RuntimeError):
    def __init__(self, code):
        self.code = code if isinstance(code, int) else 0
        super().__init__(f"graph_{self.code}")


def checked(response):
    if response.status_code >= 400:
        try:
            error = response.json().get("error", {})
            print("[FACEBOOK] Graph HTTP", response.status_code, "code", error.get("code"), "subcode", error.get("error_subcode"))
        except (ValueError, AttributeError):
            error = {}
        raise GraphError(error.get("code"))
    return response.json()

class AwaitingRename(RuntimeError):
    pass


def verify_page(session, root, token, target):
    headers = {"Authorization": "Bearer " + token}
    page = checked(session.get(root + "/me", params={"fields": "id,name"}, headers=headers, timeout=15))
    if str(page.get("id")) != target:
        raise RuntimeError("Facebook page identity mismatch")
    name = "".join(str(page.get("name", "")).lower().split())
    if target == DIFUNDAMOS and name == "difundamos":
        raise AwaitingRename("Facebook page name still pending")
    if name != "chaofelicevich":
        raise RuntimeError("Facebook page name mismatch")
    return root, headers


def page_access(session=requests):
    token, user, root = settings()
    if not token and user and PAGE_ID == ORIGINAL_PAGE:
        # Resolve only the intended page. Never log the returned token.
        result = checked(session.get(root + "/" + PAGE_ID,
            params={"fields": "id,name,access_token"},
            headers={"Authorization": "Bearer " + user}, timeout=15))
        if str(result.get("id")) != PAGE_ID:
            raise RuntimeError("Facebook page mismatch")
        token = result.get("access_token", "")
    if not token:
        raise RuntimeError("Facebook page token unavailable")
    return verify_page(session, root, token, PAGE_ID)


def probe(session=requests):
    try:
        target = PAGE_ID
        try:
            root, headers = page_access(session)
        except AwaitingRename:
            token = os.getenv("FB_PAGE_ACCESS_TOKEN", "").strip()
            if not token:
                return None
            target = ORIGINAL_PAGE
            root, headers = verify_page(session, settings()[2], token, target)
            print("[FACEBOOK] Difundamos pending name approval, original page verified")
        print("[FACEBOOK] Verified target page", target)
        return root, headers, target
    except (requests.RequestException, ValueError, TypeError, RuntimeError):
        print("[FACEBOOK] Page access unavailable; check Meta permissions or FB_PAGE_ACCESS_TOKEN")
        return None

def refresh(item, access, session=requests):
    video_id = str(item.get("direct_facebook_id") or "")
    if not video_id.isdigit() or not access:
        return
    root, headers = access[:2]
    try:
        video = checked(session.get(root + "/" + video_id,
            params={"fields": "status,permalink_url"}, headers=headers, timeout=15))
        status = video.get("status") or {}
        phase = status.get("publishing_phase") or {}
        url = video.get("permalink_url") or ""
        if url.startswith("/") and not url.startswith("//"):
            url = "https://www.facebook.com" + url
        if phase.get("status") in {"complete", "completed"} and urlsplit(url).scheme == "https" and phase.get("publish_status") == "published" and urlsplit(url).hostname in {"www.facebook.com","facebook.com","m.facebook.com","fb.watch"}:
            item.update(direct_facebook_status="published", direct_facebook_url=url)
        elif phase.get("publish_status") == "error" or phase.get("status") == "error" or status.get("video_status") == "error":
            item["direct_facebook_status"] = "failed"
        else:
            item["direct_facebook_status"] = "processing"
    except (requests.RequestException, ValueError, TypeError, RuntimeError):
        item["direct_facebook_status"] = "check_required"

def submit(item, url, caption, access, persist, session=requests):
    from delivery_scheduler import pending_platform
    if not access or not pending_platform(item, "facebook"):
        return
    if urlsplit(url).hostname != "res.cloudinary.com" or urlsplit(url).scheme != "https":
        print("[FACEBOOK] Invalid hosted video URL")
        return
    root, headers = access[:2]
    target = access[2] if len(access) == 3 else PAGE_ID
    if target not in (ORIGINAL_PAGE, DIFUNDAMOS):
        raise RuntimeError("Unknown page")
    item["direct_facebook_page_id"] = target
    stage = "start"
    item["direct_facebook_status"] = "submitting"
    persist()
    try:
        start = checked(session.post(root + "/" + target + "/video_reels",
            data={"upload_phase": "start"}, headers=headers, timeout=20))
        video_id = str(start.get("video_id") or "")
        upload = start.get("upload_url") or ""
        if not video_id.isdigit() or urlsplit(upload).hostname != "rupload.facebook.com" or urlsplit(upload).scheme != "https":
            raise RuntimeError("Invalid upload session")
        item["direct_facebook_id"] = video_id
        persist()
        stage = "upload"
        uploaded = checked(session.post(upload, headers={"Authorization": headers["Authorization"].replace("Bearer ", "OAuth ", 1), "file_url": url}, timeout=60))
        if uploaded.get("success") is not True:
            raise RuntimeError("Upload not confirmed")
        stage = "finish"
        finish = checked(session.post(root + "/" + target + "/video_reels",
            data={"upload_phase":"finish","video_id":video_id,"video_state":"PUBLISHED","description":caption[:2000]},
            headers=headers, timeout=30))
        if finish.get("success") is not True:
            raise RuntimeError("Finish not confirmed")
        item["direct_facebook_status"] = "processing"
        refresh(item, access, session)
    except (requests.RequestException, ValueError, TypeError, RuntimeError) as exc:
        # Only finish can make a Reel public. Never resend after an ambiguous finish.
        status = "check_required" if stage == "finish" else "rejected"
        reason = str(exc) if isinstance(exc, GraphError) else type(exc).__name__
        item.update(direct_facebook_status=status, direct_facebook_error=reason,
                    direct_facebook_stage=stage)
        print("[FACEBOOK]", stage, status, reason)
    finally:
        persist()


def next_format(queue):
    # Old reels predate this experiment. Keep the sequence across workflow runs.
    sequence = ("photo", "album", "photo", "photo", "reel",
                "photo", "photo", "album", "photo", "photo")
    count = sum(row.get("direct_facebook_page_id") == DIFUNDAMOS
                and bool(row.get("facebook_format"))
                and row.get("direct_facebook_status") in {"published", "processing", "accepted"}
                for row in queue)
    return sequence[count % len(sequence)]


def publish_cards(row, paths, caption, access, stamp, persist, session=requests):
    import json
    from delivery_scheduler import pending_platform
    if not access or access[2:] != (DIFUNDAMOS,) or not 1 <= len(paths) <= 10 or not pending_platform(row, "facebook"):
        return
    root, headers, target = access
    base = root + "/" + target
    row.update(direct_facebook_page_id=target, facebook_attempt_at=stamp,
               facebook_format="album" if len(paths)>1 else "photo",
               direct_facebook_status="submitting")
    persist()
    try:
        attachments = []
        for path in paths:
            with path.open("rb") as image:
                result = checked(session.post(base + "/photos", headers=headers, timeout=45,
                    data={"published":"false"}, files={"source":(path.name, image, "image/jpeg")}))
            key = str(result.get("id", ""))
            if not key.isdigit():
                raise ValueError("Missing attachment")
            attachments.append({"media_fbid":key})
        post = checked(session.post(base + "/feed", headers=headers, timeout=30,
            data={"message":caption, "attached_media":json.dumps(attachments)}))
        key = str(post.get("id", ""))
        if not key.removeprefix(target + "_").isdigit():
            raise ValueError("Missing post")
        row.update(direct_facebook_id=key, direct_facebook_status="published",
                   direct_facebook_url="https://www.facebook.com/"+target+"/posts/"+key.split("_")[-1])
    except GraphError as exc:
        row.update(direct_facebook_status="failed", direct_facebook_error=str(exc))
    except (OSError, ValueError, AttributeError, requests.RequestException) as exc:
        row.update(direct_facebook_status="check_required", direct_facebook_error=type(exc).__name__)
    persist()

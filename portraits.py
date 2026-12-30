"""Rights-aware, identity-aware football portraits.

Never reuse arbitrary Google/agency photos. Resolve a precise football-person
entity on Wikidata; use its primary Wikimedia Commons portrait ONLY when
machine-readable license metadata identifies CC0, public domain, CC BY or CC BY-SA.
Credited photographs need the author, license and file links; ShareAlike
adaptations are shared under that same CC BY-SA license.
If any validation is uncertain, the caller gets None and renders custom art.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import time
from html import unescape
from urllib.parse import quote, urlsplit
import unicodedata
from pathlib import Path

import requests
from PIL import Image, ImageOps

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "ChaoFelicevichFootballBot/2.1 (https://github.com/rchiup/futbol-news-bot) python-requests"
ALLOWED_LICENSES = {"cc0", "public domain", "public domain mark"}
ATTRIBUTION_LICENSES = {"cc by 4.0", "cc by 3.0", "cc by 2.0", "cc by 2.5", "cc by sa 2.5",
                        "cc by sa 4.0", "cc by sa 3.0", "cc by sa 2.0"}
FOOTBALL_DESCRIPTIONS = ("football", "soccer", "futbolista", "fútbol", "footballer",
                         "football manager", "football coach", "futebolista")
MAX_DOWNLOAD_BYTES = 8 * 1024 * 1024


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", value.casefold().replace("ı", "i").replace("ø", "o").replace("ł", "l").replace("đ", "d"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def name_in_story(name: str, title: str, summary: str) -> bool:
    """LLM-proposed subject must occur verbatim in source context."""
    norm = normalize(name)
    if not norm or len(norm.split()) < 2 or len(norm) < 6 or len(norm) > 70:
        return False
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(norm) + r"(?![a-z0-9])",
                          normalize(title + " " + summary)))


def _get_json(session, endpoint: str, params: dict) -> dict:
    for attempt in range(3):
        response = session.get(endpoint, params={**params, "format": "json"},
                               headers={"User-Agent": USER_AGENT}, timeout=13)
        asked = str((getattr(response, "headers", None) or {}).get("Retry-After") or "6")
        if getattr(response, "status_code", 200) != 429 or attempt == 2 or not asked.isdigit() or int(asked) > 20:
            break
        time.sleep(max(1, int(asked)))
    if getattr(response, "status_code", 200) == 429:
        THROTTLED.append(endpoint)
    response.raise_for_status()
    return response.json()


# "Argentine football club" also contains "football".
NOT_A_PERSON = re.compile(r"\b(?:club|team|season|stadium|competition|tournament|league|rivalry|venue|match|"
                          r"equipo|estadio|torneo|temporada|disambiguation)\b(?! (?:player|manager|coach))")


# Requests Wikimedia refused in this process. Another run gets another IP.
THROTTLED: list[str] = []


def photo_year(text: str) -> int | None:
    years = [int(y) for y in re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", re.sub(r"<[^>]+>", " ", text))]
    return min(years) if years else None


def _check_commons_file(subject: str, qid: str, filename: str, session=requests, *, free_index=False) -> dict | None:
    """Check the exact Commons file's machine-readable metadata and credits."""
    if not filename or len(filename) > 200 or "/" in filename or "|" in filename:
        return None
    commons = _get_json(session, COMMONS_API, {
        "action": "query", "prop": "imageinfo", "titles": "File:" + filename,
        "iiprop": "url|size|mime|extmetadata", "iiurlwidth": "1920",
    })
    for page in commons.get("query", {}).get("pages", {}).values():
        photo = photo_from_page(subject, qid, filename, page, free_index=free_index)
        if photo:
            return photo
    return None


def photo_from_page(subject: str, qid: str, filename: str, page: dict, *, free_index=False) -> dict | None:
    """Licence, credit and size checks for one Commons file already looked up."""
    if not filename or len(filename) > 200 or "/" in filename or "|" in filename:
        return None
    for record in page.get("imageinfo", []):
        meta = record.get("extmetadata", {})
        license_name = str(meta.get("LicenseShortName", {}).get("value", "")).strip().lower()
        license_url = str(meta.get("LicenseUrl", {}).get("value", ""))
        rights = str(meta.get("Copyrighted", {}).get("value", "")).strip().lower()
        inferred = []
        license_url = license_url.strip().replace("http://creativecommons.org/", "https://creativecommons.org/")
        match = re.fullmatch(r"https://creativecommons.org/licenses/(by(?:-sa)?)/(2[.]0|2[.]5|3[.]0|4[.]0)/?", license_url)
        if not license_name and match:
            license_name = "cc " + match[1] + " " + match[2]
            inferred.append("name_from_url")
        if match:
            license_url = license_url.rstrip("/") + "/"
        normalized_license = re.sub(r"\s+", " ", license_name.replace("-", " ").replace("_", " "))
        public_domain = normalized_license in ALLOWED_LICENSES
        credited = normalized_license in ATTRIBUTION_LICENSES
        indexed = (free_index and not license_name and not license_url and rights in {"", "0", "false"}
                   and not any(meta.get(k,{}).get("value") for k in ("Restrictions","Permission","UsageTerms","License")))
        if indexed:
            inferred.append("free_index")
            license_name = "unspecified"
        if not (public_domain or credited or indexed):
            continue
        artist_html = str(meta.get("Artist", {}).get("value", ""))
        artist = " ".join(unescape(re.sub(r"<[^>]+>", " ", artist_html)).split())[:95]
        share_alike = normalized_license.startswith("cc by sa ")
        if credited:
            expected = "by-sa" if share_alike else "by"
            version = normalized_license.split()[-1]
            if len(artist) < 3:
                continue
            canonical = f"https://creativecommons.org/licenses/{expected}/{version}/"
            if not license_url:
                license_url = canonical
                inferred.append("url_from_name")
            if not license_url.startswith(canonical):
                continue
        elif normalized_license != "cc0" and rights not in {"", "false", "0"}:
            continue
        if record.get("mime", "") not in {"image/jpeg", "image/png", "image/webp"}:
            continue
        if int(record.get("width", 0)) < 400 or int(record.get("height", 0)) < 400:
            continue
        url = record.get("thumburl") or record.get("url") or ""
        if not url.startswith("https://upload.wikimedia.org/"):
            continue
        return {
            "subject": subject, "wikidata_id": qid, "inferred_metadata": inferred,
            "image_url": url, "license": license_name,
            "license_url": license_url, "commons_filename": filename,
            "photographer": artist if credited or indexed else "",
            "credit_required": credited or indexed, "share_alike": share_alike,
            "width": int(record.get("width", 0)), "height": int(record.get("height", 0)),
            "taken_on": "-".join(dated.groups()) if (dated := re.search(r"\b((?:19|20)\d{2})-(0[1-9]|1[0-2])\b", str(meta.get("DateTimeOriginal", {}).get("value", "")))) else "",
            "scene": " ".join(page_context(page)).replace("|", " ")[:500],
            "taken": photo_year(str(meta.get("DateTimeOriginal", {}).get("value", "")) or filename),
            "file_page": "https://commons.wikimedia.org/wiki/File:" + quote(filename.replace(" ", "_")),
        }
    return None


def page_context(page: dict) -> tuple[str, str]:
    """What Commons says a file shows: its categories, and its description."""
    meta = ((page.get("imageinfo") or [{}])[0]).get("extmetadata", {})
    text = lambda key: normalize(unescape(re.sub(r"<[^>]+>", " ", str(meta.get(key, {}).get("value", "")))))
    return "|".join(normalize(c) for c in str(meta.get("Categories", {}).get("value", "")).split("|")), text("ImageDescription")


def find_portrait(subject: str, session=requests) -> dict | None:
    """Find a verified football-person portrait, with wider Commons photo coverage."""
    search = _get_json(session, WIKIDATA_API, {
        "action": "wbsearchentities", "search": subject,
        "language": "en", "uselang": "en", "type": "item", "limit": 7,
    })
    exact = [
        row for row in search.get("search", [])
        if normalize(row.get("label", "")) == normalize(subject)
        and any(w in row.get("description", "").lower() for w in FOOTBALL_DESCRIPTIONS)
        and not NOT_A_PERSON.search(row.get("description", "").lower())
    ]
    if len(exact) != 1:
        return None
    qid = exact[0].get("id", "")
    if not re.fullmatch(r"Q[0-9]{1,12}", qid):
        return None
    details = _get_json(session, WIKIDATA_API, {
        "action": "wbgetentities", "ids": qid, "props": "claims",
    })
    claims = details.get("entities", {}).get(qid, {}).get("claims", {})
    statements = claims.get("P18", [])
    if statements:
        filename = statements[0].get("mainsnak", {}).get("datavalue", {}).get("value", "")
        photo = _check_commons_file(subject, qid, filename, session)
        if photo:
            photo["identity"] = "wikidata"
            return photo

    # When Wikidata's profile photo has incompatible rights, search the Commons
    # file index for alternative portraits explicitly naming this same person.
    # Never search for random football images or rely on a Google thumbnail.
    found = _get_json(session, COMMONS_API, {
        "action": "query", "list": "search",
        "srsearch": f'intitle:"{subject}"', "srnamespace": "6", "srlimit": "12",
        "srprop": "",
    })
    subject_words = normalize(subject).split()
    alternatives = []
    for result in found.get("query", {}).get("search", []):
        title = str(result.get("title", ""))
        if not title.startswith("File:"):
            continue
        filename = title[5:]
        name_words = normalize(filename).split()
        if all(word in name_words for word in subject_words):
            alternatives.append(filename)
    for filename in alternatives[:5]:
        photo = _check_commons_file(subject, qid, filename, session)
        if photo:
            return photo
    return None


def photo_attribution(info: dict | None) -> str:
    """Return legally required image credit, not a news-source attribution."""
    if not info or not info.get("credit_required"):
        return ""
    author = str(info.get("photographer", "")).strip()
    license_name = str(info.get("license", "")).strip().upper()
    page = str(info.get("file_page", "")).strip()
    license_url = str(info.get("license_url", "")).strip()
    if indexed_free(info):
        return "📷 Foto de archivo: " + (author or "Wikimedia Commons") + " · recorte y edición. " + page
    if not author or not (page.startswith("https://commons.wikimedia.org/wiki/File:") or
                          page.startswith("https://www.flickr.com/photos/")):
        raise ValueError("Licensed photo is missing attribution details")
    if not license_url.startswith("https://creativecommons.org/licenses/by"):
        raise ValueError("Licensed photo is missing Creative Commons license URL")
    extra = (" · Gráfica adaptada bajo la misma licencia CC BY-SA."
             if info.get("share_alike") else "")
    provider = "Wikimedia Commons" if "wikimedia.org" in page else "Flickr (Openverse)"
    return f"📷 Foto: {author} · {license_name} · {provider} (recorte y edición). {page} · {license_url}{extra}"


def indexed_free(info):
    return (info.get("license") == "unspecified" and "free_index" in info.get("inferred_metadata", [])
            and info.get("photo_provider") in {"Wikipedia es", "Wikipedia en"}
            and info.get("credit_required") and not info.get("license_url")
            and str(info.get("image_url")).startswith("https://upload.wikimedia.org/wikipedia/commons/")
            and str(info.get("file_page")).startswith("https://commons.wikimedia.org/wiki/File:"))


def reusable_rights(info):
    if not isinstance(info, dict):
        return False
    license_name = " ".join(str(info.get("license") or "").lower().replace("-", " ").split())
    if indexed_free(info):
        return True
    if license_name in ALLOWED_LICENSES | {"pdm"}:
        return bool(info.get("file_page"))
    if license_name not in ATTRIBUTION_LICENSES or not info.get("credit_required"):
        return False
    try:
        return bool(photo_attribution(info))
    except ValueError:
        return False


def photo_attribution_compact(info: dict | None) -> str:
    """Short public credit; full source/licence record remains attached to media.

    CC-licensed photos must still identify their creator and licence, note
    adaptations, and preserve the original-file and licence links elsewhere in
    the public post metadata. Never present unattributed stock photographs.
    """
    if not info or not info.get("credit_required"):
        return ""
    if indexed_free(info):
        return photo_attribution(info)
    # Validate and retain the full rights trail instead of simply dropping it.
    photo_attribution(info)
    author = " ".join(str(info.get("photographer", "")).split())
    licence = str(info.get("license", "")).upper()
    note = " · editada" if info.get("share_alike") else ""
    return f"📷 Foto: {author} · {licence}{note}"


def photo_credit_on_image(info: dict | None) -> str:
    """Author, licence and edit notice as printed on the picture itself.

    Creative Commons lets the credit go wherever is reasonable for the medium.
    Burned into the image it survives reposts and keeps the caption clean.
    """
    if not info or not info.get("credit_required"):
        return ""
    photo_attribution(info)  # Same validation of author, page and licence.
    # Flickr imports read "Name from Town, Country": the author is the name.
    author = re.split(r"\s+from\s+", " ".join(str(info.get("photographer") or "").split()))[0]
    if indexed_free(info):
        return f"Foto de archivo: {author or 'Wikimedia Commons'} · editada"
    provider = "Wikimedia Commons" if "wikimedia.org" in str(info.get("file_page")) else "Flickr"
    return f"Foto: {author} · {str(info.get('license')).upper()} · {provider} · editada"


def download_portrait(info: dict, destination: Path, session=requests) -> Path:
    """Download licensed Commons media; respect origin denials and rate limits."""
    url = str(info.get("image_url", ""))
    if not url.startswith("https://upload.wikimedia.org/wikipedia/commons/"):
        raise ValueError("Untrusted Commons upload host")
    cached = photo_cache_path(url)
    if cached and cached.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, destination)
        return destination
    response = None
    for source_url in download_urls(url, int(info.get("width") or 0)):
        response = _patient_get(session, source_url)
        if getattr(response, "status_code", 200) not in (400, 404, 500, 502, 503, 504):
            break
    if getattr(response, "status_code", 200) in (401, 403, 429):
        raise ValueError(f"Commons photo unavailable: HTTP {response.status_code}, retry after "
                         + str(getattr(response, "headers", {}).get("Retry-After")))
    response.raise_for_status()
    if len(response.content) > MAX_DOWNLOAD_BYTES:
        raise ValueError("Portrait is too large")
    with Image.open(io.BytesIO(response.content)) as source:
        if source.width < 400 or source.height < 400:
            raise ValueError("Portrait resolution too low")
        img = ImageOps.exif_transpose(source).convert("RGB")
        img.thumbnail((1920, 1920))
        destination.parent.mkdir(parents=True, exist_ok=True)
        img.save(destination, "JPEG", quality=89, optimize=True)
    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(destination, cached)
    return destination


def download_urls(url: str, width: int = 0) -> list[str]:
    """Standard Commons thumbnail first: originals are heavier and throttled sooner."""
    path = urlsplit(url).path.removeprefix("/wikipedia/commons/").removeprefix("thumb/").split("/")
    if len(path) < 3 or not all(path[:3]):
        return [url]
    file = "/".join(path[:3])
    original = "https://upload.wikimedia.org/wikipedia/commons/" + file
    size = 1280 if not width or width > 1280 else 960 if width > 960 else 0
    thumb = f"https://upload.wikimedia.org/wikipedia/commons/thumb/{file}/{size}px-{path[2]}"
    mirror = f"https://thumb.wikimedia.org/wikipedia/commons/thumb/{file}/{size or 960}px-{path[2]}"
    return ([thumb] if size else []) + [original, mirror]


def _patient_get(session, url: str):
    """GitHub runners share IPs, so Commons often answers 429. Wait as asked, then retry."""
    for attempt in range(3):
        response = session.get(url, headers={"User-Agent": USER_AGENT}, timeout=14)
        if getattr(response, "status_code", 200) != 429:
            break
        asked = str(getattr(response, "headers", {}).get("Retry-After") or "")
        wait = int(asked) if asked.isdigit() else 6
        if wait > 25 or attempt == 2:
            break
        time.sleep(max(1, wait))
    if getattr(response, "status_code", 200) == 429:
        THROTTLED.append(url)
    return response


def photo_cache_path(url: str) -> Path | None:
    """Downloaded originals kept between runs, so publishing never waits on Commons."""
    root = os.getenv("PHOTO_CACHE", "").strip()
    if not root:
        return None
    return Path(root).expanduser() / (hashlib.sha256(url.split("?")[0].encode()).hexdigest()[:32] + ".jpg")

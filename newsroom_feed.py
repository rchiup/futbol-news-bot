"""Only public posts. Do not expose source bodies, draft copy or delivery metadata."""
from urllib.parse import urlsplit
from datetime import datetime
import re
import key_facts
from social_learning import section


def stories(queue):
    posts = []
    for row in sorted(queue, key=lambda r:str(r.get("posted_at") or ""), reverse=True):
        if not row.get("instagram_media_id") or row.get("quality_hold") or row.get("status") != "published":
            continue
        if not row.get("headline") or not row.get("caption") or key_facts.error(row):
            continue
        try:
            datetime.fromisoformat(row["posted_at"])
            url = row.get("source_url") or ""
            link = urlsplit(url)
        except (KeyError, ValueError, TypeError):
            continue
        if link.scheme != "https" or not link.hostname or link.username or "\\" in url:
            continue
        if "pasillo del campe" in row.get("title","").lower() and "pasillo" not in row["caption"].lower():
            continue
        posts.append(dict(id=row["id"], title=row["headline"], date=row["posted_at"],
                          category=section(row), body=re.split(r"\n(?:Fuente|📷|#)",row["caption"])[0],
                          link=url))
        if len(posts) == 60:
            break
    return posts

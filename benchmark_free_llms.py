"""TEMPORARY trial of the proofreader. Restored in the next commit."""
import json, time
import editorial, free_llm, copy_review
from pathlib import Path
free_llm.USAGE = Path("/tmp/usage.json")
rows = {r["id"]: r for r in editorial.load_queue()}
for n, i in enumerate(['d4c38a81f7ebbd13e950', '2e01b5904079d4847cac', 'dec7605e4c836c71de2f', '3c5f1726d13f7c8a80d5', '132e5542bafb7d9eb8c2', '9ec29a3dcfb9cab1e17a', 'baa8c9d89c797a40914f', '03adbc6bca1a05645128']):
    if n: time.sleep(18)
    copy_review._calls = 0
    item = {k: v for k, v in rows[i].items() if k not in ("instagram_media_id", "reel_video_url", "tiktok_video_url")}
    raws = []
    real = copy_review._check
    def spy(raw, row):
        try:
            return real(raw, row)
        except Exception as exc:
            raws.append([str(exc)[:80], raw.get("headline"), raw.get("caption")])
            raise
    copy_review._check = spy
    old = (item["headline"], item["caption"])
    held = copy_review.run(item)
    copy_review._check = real
    print("PRUEBA", json.dumps(dict(estado=item.get("copy_review"), held=held, antes=old, despues=(item["headline"], item["caption"]), rechazos=raws), ensure_ascii=False), flush=True)

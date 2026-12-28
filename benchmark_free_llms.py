"""Temporary trial: do real models take the player's name from the link? Publishes nothing."""
import json, time
import editorial, free_llm
q = editorial.load_queue()
keys = ("Tras el descenso, Botafogo sum", "Atento, Boca: desde M", "Oficial: Argentinos Juniors present", "Atención, Boca: Palmeiras tiene cerrado",
        "Central Córdoba metió un refuerzo", "Mourinho reaches decision on selling Vinicius")
for k in keys:
    x = next((r for r in q if str(r.get("title", "")).startswith(k)), None)
    if not x:
        print("TRIAL missing", k); continue
    item = {f: x.get(f) for f in ("id", "title", "description", "article_context", "source", "source_url", "sport", "published_at")}
    print("TRIAL SOURCE", item["title"], "|", item["source_url"])
    try:
        values, provider = free_llm.generate(editorial.ai_messages(item), validator=lambda raw: editorial.validate_llm_copy(raw, item))
        print("TRIAL OK", provider, json.dumps({f: values[f] for f in ("headline", "caption")}, ensure_ascii=False))
    except Exception as exc:
        print("TRIAL REJECTED", type(exc).__name__, str(exc)[:300])
    time.sleep(8)

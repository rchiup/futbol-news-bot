"""TEMPORARY: real answers with the new prompt. Reverted in the next commit."""
import json, time
import editorial, free_llm, platform_strategy
IDS = ['8d3d255cd0949a0e2512', '0a085a977200ef2d91de', '5ebb63b8d003677fb7b7', '132e5542bafb7d9eb8c2', '9ec29a3dcfb9cab1e17a']
rows = {r["id"]: r for r in editorial.load_queue()}
for n, i in enumerate(IDS):
    if n: time.sleep(45)
    item = rows[i]
    raw = {}
    def check(data):
        raw.update(data)
        return editorial.validate_llm_copy(data, item)
    out = {"antes": item["headline"], "fuente": item["title"]}
    try:
        new = free_llm.one("groq", editorial.ai_messages(item), validator=check, usage_path="/tmp/usage.json")
        out.update(estado="ok", despues=new["headline"], texto=new["caption"], pregunta=platform_strategy.hot_hook(dict(item, **new)))
    except Exception as exc:
        out.update(estado="rechazado: " + str(exc)[:100], despues=raw.get("headline"), texto=raw.get("caption"))
    print("PRUEBA", json.dumps(out, ensure_ascii=False), flush=True)

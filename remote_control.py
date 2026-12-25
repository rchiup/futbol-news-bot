"""Owner orders from Claude/ChatGPT, delivered by the mkp-mcp Worker.

fetch  -> downloads pending orders before the editorial run
apply  -> called by editorial.run(); each order is applied exactly once
report -> after the queue is pushed, sends a compact picture back to the Worker

Both requests prove they come from this workflow with GitHub's identity token,
so there is no shared key. If the Worker is unreachable the bot keeps working.
"""
import json
import os
import re
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

import delivery_state

ROOT = Path(__file__).resolve().parent
WORKER = "https://mkp-mcp.raimundochiupc.workers.dev"
STATE = "remote_control.json"
KEEP_RESULTS = 50
PLATFORMS = delivery_state.PLATFORMS
OPEN = {"not_attempted", "queued", "ready"}
ON_BOARD = {"draft", "awaiting_ai", "published", "crossposted_only", "publish_error"}
ACTIONS = {"aprobar": "approve", "rechazar": "reject", "automatico": "auto"}


def read(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_state(folder):
    state = read(Path(folder) / STATE, {})
    state = state if isinstance(state, dict) else {}
    return {"last_id": int(state.get("last_id") or 0), "paused": bool(state.get("paused")),
            "results": list(state.get("results") or [])}


class Refused(Exception):
    """The order cannot be applied; the message is shown to the owner."""


def find(queue, identifier):
    row = next((r for r in queue if str(r.get("id")) == identifier), None)
    if row is None:
        raise Refused("No encontré esa noticia en la cola.")
    return row


def open_platforms(row, wanted=PLATFORMS):
    return [p for p in wanted if delivery_state.platform_state(row, p) in OPEN]


def decide(row, action, platforms):
    """Keep the last issue number so the web board's older decisions don't come back."""
    decisions = row.setdefault("editor_decisions", {})
    for p in platforms:
        decisions[p] = {"action": action, "issue": (decisions.get(p) or {}).get("issue", 0)}


def order_decide(args, queue, **_):
    row = find(queue, args["id"])
    wanted = [p for p in args.get("redes") or PLATFORMS if p in PLATFORMS]
    platforms = open_platforms(row, wanted)
    if not platforms:
        raise Refused("Ya se había enviado a esas redes; no se puede cambiar.")
    decide(row, ACTIONS[args["accion"]], platforms)
    sent = [p for p in wanted if p not in platforms]
    return ("Decisión guardada para " + ", ".join(platforms) + "."
            + (" Ya enviada antes a " + ", ".join(sent) + "." if sent else ""))


def order_edit(args, queue, check, **_):
    row = find(queue, args["id"])
    if row.get("status") not in ON_BOARD - {"awaiting_ai"}:
        raise Refused("La noticia todavía no tiene borrador o ya no está vigente.")
    if not open_platforms(row):
        raise Refused("Ya se envió a todas las redes; no se puede editar.")
    changed = {**row, "headline": args.get("titular") or row.get("headline"),
               "caption": args.get("texto") or row.get("caption")}
    problem = check(changed, queue)
    if problem:
        raise Refused("El control de calidad no aceptó el texto: " + problem)
    row.setdefault("text_before_owner_edit", {"headline": row.get("headline"), "caption": row.get("caption")})
    row.update(headline=changed["headline"], caption=changed["caption"])
    return "Texto cambiado para las redes que faltan: " + ", ".join(open_platforms(row)) + "."


def order_add(args, queue, check, created, identifier, classify):
    url = args["fuente_url"]
    same = next((r for r in queue if r.get("source_url") == url and r.get("status") in ON_BOARD), None)
    if same:
        raise Refused(f"Esa noticia ya está en la cola con id {same.get('id')}.")
    subject = args.get("protagonista") or ""
    row = {"id": f"manual-mcp-{identifier}", "title": args["titulo_fuente"], "description": args["datos_fuente"],
           "source_url": url, "source": re.sub(r"^www\.", "", urlsplit(url).hostname or "")[:42],
           "headline": args["titular"], "caption": args["texto"], "published_at": created, "queued_at": created,
           "status": "draft", "score": 1000, "llm_provider": "manual_verified", "manual_requested": True,
           "visual_subject": subject, "visual_entities": {"personas": [subject] if subject else []}}
    row.update(classify(row))
    problem = check(row, queue)
    if problem:
        raise Refused("El control de calidad no aceptó la noticia: " + problem)
    if args.get("publicar_pronto"):
        decide(row, "approve", PLATFORMS)
    queue.append(row)
    return f"Noticia agregada con id {row['id']}."


ORDERS = {"decidir": order_decide, "editar": order_edit, "agregar": order_add}


def apply(queue, folder, check, classify, persist):
    """Apply new orders once and honour a saved pause. Returns True while publishing is paused."""
    state = load_state(folder)
    source = os.getenv("REMOTE_ORDERS_FILE", "")
    orders = read(source, []) if source else []
    fresh = [o for o in orders if isinstance(o, dict) and isinstance(o.get("id"), int) and o["id"] > state["last_id"]]
    for order in sorted(fresh, key=lambda o: o["id"]):
        ok = True
        try:
            args = order.get("args") or {}
            if order.get("type") == "pausa":
                state["paused"] = args["pausar"] is True
                detail = "Publicaciones en pausa." if state["paused"] else "Publicaciones reanudadas."
            else:
                detail = ORDERS[order["type"]](args, queue, check=check, created=order["created_at"],
                                               identifier=order["id"], classify=classify)
        except Refused as exc:
            ok, detail = False, str(exc)
        except Exception as exc:  # one malformed order must never stop the newsroom
            ok, detail = False, "Orden inválida (" + type(exc).__name__ + ")."
        state["last_id"] = order["id"]
        state["results"].append({"id": order["id"], "ok": ok, "detail": detail})
        print(f"[REMOTE] order={order['id']} type={order.get('type')} ok={ok}")
    if fresh:
        state["results"] = state["results"][-KEEP_RESULTS:]
        persist()
        target = Path(folder) / STATE
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(target)
    return state["paused"]


def _stamp(raw):
    try:
        value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def snapshot(folder, now=None):
    now = now or datetime.now(timezone.utc)
    folder = Path(folder)
    queue, engine = read(folder / "queue.json", []), read(folder / "engine_status.json", {})
    metrics, growth = read(folder / "metrics.json", {}), read(folder / "growth_report.json", {})
    published = {}
    for p in PLATFORMS:
        field = "posted_at" if p == "instagram" else p + "_attempt_at"
        published[p] = sum(1 for r in queue if (s := _stamp(r.get(field))) and timedelta(0) <= now - s <= timedelta(hours=24)
                           and delivery_state.platform_state(r, p) == "published")
    followers = [f for f in metrics.get("followers") or [] if f.get("instagram") is not None]
    week = [f for f in followers if (s := _stamp(f.get("at"))) and now - s <= timedelta(days=7)]
    titles = {str(r.get("id")): r.get("headline") or r.get("title") for r in queue}
    shorts = [{"titular": titles.get(str(v.get("story_id"))), "url": "https://youtu.be/" + k, "vistas": v["views"],
               "likes": v.get("likes")} for k, v in ((metrics.get("youtube") or {}).get("media") or {}).items()
              if v.get("views") is not None]
    keep = ("headline", "format", "team", "views", "reach", "likes", "comments", "shares")
    return {
        "schema": 1, "generated_at": now.isoformat(), "control": load_state(folder),
        "motor": {"ultimo_ciclo": engine.get("checked_at_utc"), "publicacion_activa": engine.get("auto_publish_enabled"),
                  "estados_de_la_cola": engine.get("statuses"),
                  "redaccion_ia_hoy": {k: {f: v.get(f) for f in ("attempts", "success", "rejections", "last_error")}
                                       for k, v in ((engine.get("free_llm_metrics") or {}).get("providers") or {}).items()}},
        "publicadas_24h": published,
        "alertas": [{"clave": k, "mensaje": a.get("message"), "desde": a.get("since")}
                    for k, a in (read(folder / "alerts.json", {}).get("active") or {}).items()],
        "noticias": read(folder / "editor_board.json", []),
        "rendimiento": {
            "seguidores_instagram": followers[-1]["instagram"] if followers else None,
            "seguidores_hace_7_dias": week[0]["instagram"] if week else None,
            "instagram_24h_por_post": {"posts_medidos": growth.get("posts_with_metrics"),
                                       "mejores": [{k: t.get(k) for k in keep} for t in (growth.get("top") or [])[:8]],
                                       "por_grupo": {g: {k: {"posts": v.get("n"), "vistas_mediana": v.get("views_median"),
                                                             "muestra_suficiente": v.get("conclusive")} for k, v in rows.items()}
                                                     for g, rows in (growth.get("groups") or {}).items()
                                                     if g in ("team", "format", "hour_block", "headline_style")}},
            "youtube": {"shorts_medidos": len(shorts), "vistas_mediana": statistics.median(s["vistas"] for s in shorts) if shorts else None,
                        "mejores": sorted(shorts, key=lambda s: s["vistas"], reverse=True)[:8]}},
    }


def identity(session=requests):
    """Short-lived token signed by GitHub for this workflow run."""
    response = session.get(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"], params={"audience": WORKER},
                           headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]}, timeout=10)
    response.raise_for_status()
    return {"Authorization": "Bearer " + response.json()["value"]}


def main(command, session=requests):
    folder = ROOT / "data"
    try:
        if command == "fetch":
            response = session.get(WORKER + "/chao-bot/ordenes", params={"after": load_state(folder)["last_id"]},
                                   headers=identity(session), timeout=10, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            orders = response.json()["ordenes"]
            target = Path(os.environ["REMOTE_ORDERS_FILE"])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(orders), encoding="utf-8")
            print(f"[REMOTE] pending orders: {len(orders)}")
        else:
            response = session.post(WORKER + "/chao-bot/informe", json=snapshot(folder),
                                    headers=identity(session), timeout=15, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            print("[REMOTE] report delivered")
    except (requests.RequestException, OSError, ValueError, KeyError, TypeError) as exc:
        reason = str(exc) if type(exc) is ValueError and str(exc).startswith("HTTP ") else type(exc).__name__
        print(f"::warning::Remote control {command} unavailable ({reason}); the bot continues without it")


if __name__ == "__main__":
    main(sys.argv[1])

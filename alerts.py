"""Operational alerts derived from persisted state, de-duplicated.

Each alert has a stable fingerprint. It is announced (GitHub ::error:: /
::warning:: annotation + data/alerts.json) when it first appears and again
only after RENOTIFY_HOURS, so the same outage does not spam. Resolved
alerts are recorded. No tokens or raw provider responses are read.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import delivery_state

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "data" / "alerts.json"
RENOTIFY_HOURS = 6


def _dt(raw):
    try:
        d = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def evaluate(queue, engine, llm, now):
    found = {}

    def add(key, severity, message):
        found[key] = {"severity": severity, "message": message}

    beat = _dt((engine or {}).get("checked_at_utc"))
    if not beat or now - beat > timedelta(minutes=45):
        add("engine_heartbeat_stale", "error", "El motor editorial no reporta hace más de 45 min.")
    posts = sorted(filter(None, (_dt(r.get("posted_at")) for r in queue if r.get("instagram_media_id"))))
    if not posts or now - posts[-1] > timedelta(hours=3):
        add("no_instagram_posts_3h", "error", "Sin publicaciones confirmadas en Instagram en 3 horas.")
    recent_errors = [r for r in queue if r.get("status") == "publish_error" and (_dt(r.get("format_attempt_at")) or now - timedelta(days=9)) > now - timedelta(hours=6)]
    if len(recent_errors) >= 3:
        add("instagram_consecutive_failures", "error", f"{len(recent_errors)} errores de publicación en Instagram en 6 h.")
    if any(str(r.get("error", "")).startswith(("meta_http_401", "http_401")) for r in recent_errors):
        add("instagram_auth", "error", "Meta devolvió 401: el token de Instagram puede haber expirado.")
    providers = (llm or {}).get("providers", {})
    if providers and all(p.get("circuit_open") or p.get("demoted") for p in providers.values()):
        add("llm_all_down", "error", "Todos los proveedores LLM gratuitos están en cooldown o degradados.")
    for name, p in providers.items():
        if p.get("demoted"):
            add(f"llm_demoted_{name}", "warning", f"Proveedor LLM {name} degradado por fallas sistemáticas.")
    backlog = sum(1 for r in queue if r.get("status") in ("awaiting_ai", "draft"))
    if backlog >= 40:
        add("backlog", "warning", f"{backlog} noticias acumuladas sin publicar.")
    for platform in ("tiktok", "youtube"):
        states = [delivery_state.platform_state(r, platform) for r in queue
                  if (_dt(r.get(platform + "_attempt_at") or r.get("crosspost_attempt_at")) or now - timedelta(days=9)) > now - timedelta(hours=24)]
        if states.count("quota_exhausted") >= 2:
            add(f"{platform}_quota", "warning", f"Cuota de {platform} agotada en las últimas 24 h.")
        if states and states.count("rejected") >= max(3, len(states) // 2):
            add(f"{platform}_failing", "error", f"Más de la mitad de los envíos a {platform} fallaron en 24 h.")
    if any(r.get("threads_removed_at") for r in queue):
        add("threads_post_removed", "error", "Un post de Threads ya no aparece en el perfil. Threads quedó detenido hasta que alguien lo revise.")
    reel_fail = [r for r in queue if r.get("publish_format") == "image" and str(r.get("format_reason", "")).startswith(("below_target", "video_priority"))
                 and (_dt(r.get("format_attempt_at")) or now - timedelta(days=9)) > now - timedelta(hours=6)]
    if len(reel_fail) >= 3:
        add("reel_render_fallbacks", "warning", "Reels elegidos que terminaron como imagen: revisar renderizado/TTS.")
    return found


def update(found, now, path=STATE):
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    active = state.get("active", {})
    resolved = state.get("resolved", [])
    announce = []
    for key, alert in found.items():
        previous = active.get(key)
        last = _dt((previous or {}).get("notified_at"))
        if not previous or not last or now - last >= timedelta(hours=RENOTIFY_HOURS):
            announce.append((key, alert))
            alert["notified_at"] = now.isoformat()
        else:
            alert["notified_at"] = previous["notified_at"]
        alert["since"] = (previous or {}).get("since", now.isoformat())
        active[key] = alert
    for key in [k for k in active if k not in found]:
        resolved = (resolved + [{"key": key, "resolved_at": now.isoformat(), "since": active[key].get("since")}])[-50:]
        del active[key]
    Path(path).write_text(json.dumps({"checked_at": now.isoformat(), "active": active, "resolved": resolved},
                                     ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return announce


def main(root=ROOT, now=None):
    now = now or datetime.now(timezone.utc)

    def read(name, default):
        try:
            return json.loads((root / "data" / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default
    queue = read("queue.json", [])
    engine = read("engine_status.json", {})
    import free_llm
    llm = free_llm.summary(root / "data" / "llm_free_usage.json")
    announce = update(evaluate(queue, engine, llm, now), now, root / "data" / "alerts.json")
    for key, alert in announce:
        print(f"::{alert['severity']} title=Chao Felicevich {key}::{alert['message']}")
    return announce


if __name__ == "__main__":
    main()
    sys.exit(0)  # alerts never fail the publishing run

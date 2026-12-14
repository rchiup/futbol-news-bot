"""Static operations + growth dashboard (site/index.html) from committed data.

No secrets are read. Metrics that are not available are shown as "sin datos",
never as zero. Read-only: there are no publishing controls on this page.
"""
from __future__ import annotations

import collections
import html
import json
import statistics
import sys
from urllib.parse import urlsplit
from portraits import reusable_rights
from quality_gate import photo_safe
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import delivery_state
import free_llm

ROOT = Path(__file__).resolve().parent
TZ = ZoneInfo("America/Santiago")


def _dt(raw):
    try:
        d = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def read(root, name, default):
    try:
        return json.loads((root / "data" / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def e(value):
    return html.escape(str(value))


def na(value, suffix=""):
    return '<span class="na">sin datos</span>' if value is None else f"{e(value)}{suffix}"


def discard_reason(row):
    for key in ("quality_hold", "review_reason", "photo_deferred_reason", "moderation_reason"):
        if row.get(key):
            return str(row[key])
    if row.get("status") == "duplicate":
        return "duplicada"
    if row.get("status") == "expired":
        return "perdió vigencia"
    return row.get("status", "?")


def board_rows(queue, now):
    fields = ("id", "title", "headline", "caption", "description", "source", "source_url", "sport",
              "status", "published_at", "editor_ready_at", "editor_audience_score")
    rows = []
    for row in queue:
        stamp = _dt(row.get("published_at"))
        if (row.get("status") not in {"draft", "awaiting_ai", "published", "crossposted_only", "publish_error"}
                or not row.get("id") or not stamp or not now - timedelta(hours=12) < stamp <= now):
            continue
        card = {key: row[key] for key in fields if row.get(key) is not None}
        if card.get("caption"):
            card.pop("description", None)
        card["editor_decisions"] = {p: {"action": d["action"], "issue": d.get("issue", 0)}
                                    for p, d in (row.get("editor_decisions") or {}).items()
                                    if p in delivery_state.PLATFORMS and d.get("action") in ("approve", "reject")}
        card["delivery"] = {p: delivery_state.platform_state(row, p) for p in delivery_state.PLATFORMS}
        card["editorial_status"] = ("preparando" if row.get("status") == "awaiting_ai"
                                   else "prioridad_baja" if row.get("editor_audience_score", 0) < 25
                                   else "lista")
        card["delivery_error"] = {p: "cuota_agotada" for p in ("youtube", "tiktok")
                                  if any(row.get(f"{provider}_{p}_error") == "daily_limit"
                                         for provider in ("direct", "buffer", "zernio"))}
        if row.get("posted_at") and row.get("status") == "published" and not row.get("instagram_media_id"):
            card["delivery"]["instagram"] = "verify_pending"
        card["links"] = {p: url for p in delivery_state.PLATFORMS if card["delivery"][p] == "published"
                         and (url := delivery_state.public_url(row, p)) and url.startswith("https://")}
        photo = row.get("portrait_info")
        if reusable_rights(photo) and photo_safe(photo, row) and urlsplit(photo["image_url"]).hostname in {
                "upload.wikimedia.org", "live.staticflickr.com"}:
            card["photo"] = {k: photo.get(k) for k in ("image_url", "file_page", "license", "photographer")}
        rows.append(card)
    return rows


def write_board(path, root=ROOT, now=None):
    queue = json.loads((root / "data" / "queue.json").read_text(encoding="utf-8"))
    cards = board_rows(queue, now or datetime.now(timezone.utc))
    path.write_text(json.dumps(cards, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build(root=ROOT, now=None):
    now = now or datetime.now(timezone.utc)
    queue = read(root, "queue.json", [])
    engine = read(root, "engine_status.json", {})
    alerts = read(root, "alerts.json", {})
    metrics = read(root, "metrics.json", {})
    growth = read(root, "growth_report.json", {})
    llm = free_llm.summary(root / "data" / "llm_free_usage.json")

    posted = [r for r in queue if r.get("instagram_media_id") and _dt(r.get("posted_at"))]
    last24 = [r for r in posted if now - _dt(r["posted_at"]) <= timedelta(hours=24)]
    last7 = [r for r in posted if now - _dt(r["posted_at"]) <= timedelta(days=7)]
    reels24 = sum(r.get("publish_format") == "reel" for r in last24)
    lags = sorted((_dt(r["posted_at"]) - _dt(r.get("published_at"))).total_seconds() / 60
                  for r in last7 if _dt(r.get("published_at")))
    p50 = round(statistics.median(lags)) if lags else None
    p90 = round(lags[int(len(lags) * .9)]) if lags else None
    followers = metrics.get("followers", [])
    follower_now = followers[-1]["instagram"] if followers else None
    follower_note = ""
    if follower_now is None:
        probe = read(root, "ig_insights_probe.json", {})
        if isinstance((probe.get("account") or {}).get("followers_count"), int):
            follower_now = probe["account"]["followers_count"]
            follower_note = " (sonda " + str(probe.get("checked_at_utc", ""))[:10] + ")"
    week_ago = next((f["instagram"] for f in followers if now - _dt(f["at"]) <= timedelta(days=7)), None) if followers else None
    delivery = delivery_state.summarize(queue)
    beat = _dt(engine.get("checked_at_utc"))

    days = collections.OrderedDict()
    for i in range(13, -1, -1):
        day = (now - timedelta(days=i)).astimezone(TZ).date()
        days[day] = {"reel": 0, "image": 0}
    for r in posted:
        day = _dt(r["posted_at"]).astimezone(TZ).date()
        if day in days:
            days[day]["reel" if r.get("publish_format") == "reel" else "image"] += 1
    peak = max([v["reel"] + v["image"] for v in days.values()] + [1])
    bars = []
    bw = 34
    for i, (day, v) in enumerate(days.items()):
        x = 40 + i * (bw + 10)
        hi = 150 * v["image"] / peak
        hr = 150 * v["reel"] / peak
        bars.append(f'<rect x="{x}" y="{170 - hi - hr:.1f}" width="{bw}" height="{hr:.1f}" class="b-reel"><title>{day}: {v["reel"]} reels</title></rect>'
                    f'<rect x="{x}" y="{170 - hi:.1f}" width="{bw}" height="{hi:.1f}" class="b-img"><title>{day}: {v["image"]} imágenes</title></rect>'
                    f'<text x="{x + bw / 2}" y="186" class="ax">{day.strftime("%d/%m")}</text>'
                    f'<text x="{x + bw / 2}" y="{164 - hi - hr:.1f}" class="val">{v["reel"] + v["image"] or ""}</text>')
    chart = f'<svg viewBox="0 0 {50 + 14 * (bw + 10)} 195" role="img" aria-label="Publicaciones confirmadas por día">{"".join(bars)}</svg>'

    def kpi(label, value, sub=""):
        return f'<div class="kpi"><div class="kl">{e(label)}</div><div class="kv">{value}</div><div class="ks">{sub}</div></div>'

    growth_delta = None if follower_now is None or week_ago is None else follower_now - week_ago
    kpis = "".join([
        kpi("Seguidores IG", na(follower_now), follower_note + " 7 días: " + (na(growth_delta) if growth_delta is None else f"{growth_delta:+d}")),
        kpi("Publicadas 24 h (IG)", e(len(last24)), f"7 días: {len(last7)}"),
        kpi("Reels 24 h", f"{round(100 * reels24 / len(last24))}%" if last24 else na(None), "meta 80%"),
        kpi("Noticia → post (p50)", na(p50, " min"), f"p90: {na(p90, ' min')}"),
        kpi("TikTok confirmados", e(delivery["tiktok"].get("published", 0)), f"por verificar: {delivery['tiktok'].get('verify_pending', 0)}"),
        kpi("Shorts confirmados", e(delivery["youtube"].get("published", 0)), f"cuota agotada: {delivery['youtube'].get('quota_exhausted', 0)}"),
    ])

    plat_rows = "".join(
        f"<tr><td>{e(p)}</td>" + "".join(f"<td>{c.get(s, 0)}</td>" for s in ("published", "accepted", "processing", "verify_pending", "rejected", "quota_exhausted")) + "</tr>"
        for p, c in delivery.items())
    llm_rows = "".join(
        f"<tr><td>{e(n)}</td><td>{v.get('success', 0)}/{v.get('attempts', 0)}</td><td>{v.get('rejections', 0)}</td>"
        f"<td>{na(v.get('avg_latency_ms'), ' ms')}</td><td>{na(v.get('recent_availability'))}</td>"
        f"<td>{'<b class=bad>abierto</b>' if v.get('circuit_open') else ('<b class=warn>degradado</b>' if v.get('demoted') else '<b class=ok>ok</b>')}</td>"
        f"<td>{e(v.get('last_error') or '')}</td></tr>"
        for n, v in sorted(llm.get("providers", {}).items()))
    alert_items = "".join(f'<li class="{e(a.get("severity"))}"><b>{e(k)}</b> — {e(a.get("message"))} <span class="na">desde {e(a.get("since", "")[:16])}</span></li>'
                          for k, a in (alerts.get("active") or {}).items()) or '<li class="ok">Sin alertas activas.</li>'

    states = collections.Counter(r.get("status") for r in queue)
    reasons = collections.Counter(discard_reason(r) for r in queue if r.get("status") in ("needs_review", "duplicate", "expired"))
    reason_rows = "".join(f"<tr><td>{e(k)}</td><td>{v}</td></tr>" for k, v in reasons.most_common(12))

    def link(r):
        for p in ("tiktok", "youtube", "facebook", "twitter", "threads"):
            url = delivery_state.public_url(r, p)
            if url and url.startswith("https://"):
                yield f'<a href="{e(url)}" rel="noopener">{p}</a>'

    recent_rows = "".join(
        f"<tr><td>{_dt(r['posted_at']).astimezone(TZ).strftime('%d/%m %H:%M')}</td><td>{e(r.get('publish_format') or 'image')}</td>"
        f"<td>{e((r.get('headline') or r.get('title') or '')[:90])}</td><td>{e(r.get('sport') or '')}</td>"
        f"<td>{' '.join(link(r)) or '—'}</td></tr>"
        for r in sorted(posted, key=lambda r: r["posted_at"], reverse=True)[:25])
    pending_rows = "".join(
        f"<tr><td>{e(r.get('status'))}</td><td>{e((r.get('headline') or r.get('title') or '')[:90])}</td><td>{e(r.get('score', ''))}</td></tr>"
        for r in sorted((r for r in queue if r.get("status") in ("draft", "awaiting_ai")), key=lambda r: r.get("queued_at", ""), reverse=True)[:15])

    shorts = metrics.get("youtube") or {}
    observations = list((shorts.get("media") or {}).values())
    views = [x["views"] for x in observations if x.get("views") is not None]
    perf = (f"<p>Shorts con lectura: {len(views)} · Mediana de visualizaciones: "
            f"{na(statistics.median(views) if views else None)} · Última lectura: {e(shorts.get('observed_at') or 'sin datos')}</p>")

    recovered = [x["recovery"] for x in metrics.get("media",{}).values()
                 if (x.get("recovery") or {}).get("status") == "ok"
                 and x["recovery"].get("views") is not None]
    if recovered:
        zeros = sum(x["views"] == 0 for x in recovered)
        perf += (f"<p>Reels recuperados fuera de la ventana de comparación · {len(recovered)} "
                 f"con lectura, {zeros} sin vistas. No se incluyen en las medianas.</p>")
    groups = growth.get("groups") or {}
    if growth.get("posts_with_metrics"):
        perf += "<h3>Instagram · lecturas entre 24 y 30 horas</h3>"
        for dim, label in (("team", "Equipo"), ("layout", "Formato detallado"), ("headline_style", "Titular"), ("hook", "Inicio del video"), ("format", "Formato"), ("visual", "Visual"), ("hour_block", "Horario (Chile)"), ("chile", "Ángulo"), ("sport", "Deporte")):
            rows = "".join(f"<tr><td>{e(k)}</td><td>{v['n']}</td><td>{na(v['views_median'])}</td><td>{na(v['reach_median'])}</td>"
                           f"<td>{na(v['shares_total'])}</td><td>{na(v['saved_total'])}</td><td>{na(v['follows_total'])}</td>"
                           f"<td>{'sí' if v['conclusive'] else 'muestra chica'}</td></tr>"
                           for k, v in sorted(groups.get(dim, {}).items()))
            perf += f"<h3>{label}</h3><table><tr><th></th><th>n</th><th>Views med.</th><th>Alcance med.</th><th>Compartidos</th><th>Guardados</th><th>Follows</th><th>Muestra suficiente</th></tr>{rows}</table>"
    else:
        perf += '<p class="na">Todavía no hay métricas por publicación. El recolector toma lecturas a 1, 6, 24 y 72 h; las comparaciones aparecen con al menos 20 posts por grupo.</p>'

    next_run = beat + timedelta(minutes=15) if beat else None
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Chao Felicevich · Sala de control</title>
<style>
:root{{--bg:#080d16;--panel:#0f1724;--line:#1d2a3b;--ink:#e9eef5;--mute:#8696aa;--acc:#cdff4b;--bad:#ff5d5d;--warn:#ffc04d}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}
header{{padding:28px 32px 8px;display:flex;justify-content:space-between;align-items:end;flex-wrap:wrap;gap:12px}}
h1{{margin:0;font:800 28px/1 system-ui;letter-spacing:.02em}}h1 b{{color:var(--acc)}}
h2{{font-size:13px;text-transform:uppercase;letter-spacing:.12em;color:var(--mute);margin:0 0 14px}}h3{{font-size:14px;margin:18px 0 8px}}
main{{padding:16px 32px 48px;display:grid;gap:18px;grid-template-columns:repeat(12,1fr)}}
section{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:20px;grid-column:span 12;overflow:auto}}
.half{{grid-column:span 6}}@media(max-width:900px){{.half{{grid-column:span 12}}main,header{{padding-left:14px;padding-right:14px}}}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}}
.kpi{{border:1px solid var(--line);border-radius:10px;padding:14px}}.kl{{color:var(--mute);font-size:12px}}.kv{{font-size:28px;font-weight:800;margin:4px 0}}.ks{{color:var(--mute);font-size:12px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);white-space:nowrap}}td:nth-child(3){{white-space:normal}}th{{color:var(--mute);font-weight:600}}
.na{{color:var(--mute);font-style:italic}}.ok{{color:var(--acc)}}.bad,.error{{color:var(--bad)}}.warn,.warning{{color:var(--warn)}}
ul{{margin:0;padding-left:18px}}li{{margin:4px 0}}a{{color:var(--acc)}}
svg{{width:100%;max-width:720px;height:auto}}.b-reel{{fill:var(--acc)}}.b-img{{fill:#4f6a8f}}.ax{{fill:var(--mute);font-size:9px;text-anchor:middle}}.val{{fill:var(--ink);font-size:10px;text-anchor:middle}}
.legend span{{display:inline-block;width:10px;height:10px;border-radius:2px;margin:0 6px 0 14px}}

.editor-top{{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}}.editor-top h2{{font-size:22px;color:var(--ink);letter-spacing:-.02em;text-transform:none;margin:0}}.editor-top p{{color:var(--mute);margin:6px 0 14px}}.editor-auth{{display:flex;gap:8px;flex-wrap:wrap;align-items:center}}.editor-auth input{{background:#080d16;color:var(--ink);border:1px solid var(--line);border-radius:9px;padding:10px;max-width:260px}}.editor-btn{{cursor:pointer;border:1px solid var(--line);border-radius:9px;background:#192638;color:var(--ink);padding:9px 13px;font:600 13px system-ui}}.editor-btn:hover{{filter:brightness(1.2)}}.editor-btn:disabled{{opacity:.45;cursor:not-allowed}}.editor-btn.primary{{background:var(--acc);color:#101700;border-color:var(--acc)}}.editor-btn.reject{{color:#ff9d9d}}.editor-tabs{{display:flex;gap:8px;flex-wrap:wrap;margin:20px 0}}.editor-tabs button.active{{border-color:var(--acc);color:var(--acc)}}.editor-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:14px}}.news-card{{background:linear-gradient(145deg,#152132,#101824);border:1px solid #27364a;border-radius:14px;padding:17px;display:flex;flex-direction:column;gap:12px}}.news-card h3{{font-size:18px;line-height:1.25;margin:0}}.news-card .meta{{display:flex;justify-content:space-between;gap:8px;font-size:11px;letter-spacing:.06em;color:#a9b9cc;text-transform:uppercase}}.news-card .summary{{font-size:14px;line-height:1.5;color:#bdcad9;margin:0;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}}.news-scores{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}.news-score{{font-size:12px;color:#a9b9cc}}.news-score strong{{display:block;font-size:25px;color:var(--ink);line-height:1.4}}.score-track{{height:5px;background:#29374a;border-radius:10px;overflow:hidden}}.score-track i{{display:block;height:100%;background:var(--acc);border-radius:10px}}.score-track.hot i{{background:#ff9f55}}.news-actions{{display:flex;flex-wrap:wrap;gap:7px;margin-top:auto}}.news-state{{font-size:12px;color:var(--mute)}}.editor-feedback{{font-size:13px;color:var(--acc);min-height:20px}}.editor-note{{font-size:12px;color:var(--mute)}}
.news-card img{{width:100%;height:160px;object-fit:cover;object-position:50% 30%;border-radius:8px}}.news-card .graphic-preview{{border-left:4px solid var(--acc);padding:18px;background:#0a1420;color:white}}.news-card small{{white-space:nowrap}}
</style></head><body>
<header><h1>CHAO <b>FELICEVICH</b> · sala de control</h1>
<div class="na">Generado {now.astimezone(TZ).strftime('%d/%m/%Y %H:%M')} (Chile) · última ejecución {e(beat.astimezone(TZ).strftime('%H:%M') if beat else 'sin datos')} · próxima estimada {e(next_run.astimezone(TZ).strftime('%H:%M') if next_run else 'sin datos')}</div></header>
<main>
<section><div class="editor-top"><div><h2>Mesa editorial</h2><p>Elige las historias que merecen salir. Automático después de 60 minutos si cumplen los filtros; resultados finales verificados con prioridad inmediata.</p></div><div class="editor-auth"><input id="editor-token" type="password" autocomplete="off" placeholder="Token GitHub · acceso privado"><button class="editor-btn" id="editor-connect">Conectar</button><button class="editor-btn" id="editor-disconnect">Salir</button></div></div><div class="editor-note">Conexión recordada en este navegador hasta que pulses Salir. Usa un token exclusivo de este repositorio con Issues: Read and write. No lo uses en equipos compartidos. Escala editorial de 0 a 100 para comparar historias.</div><div id="editor-feedback" class="editor-feedback" role="status"></div><div id="editor-tabs" class="editor-tabs"></div><p class="na" id="editor-refresh">Cargando cola en vivo…</p><div id="editor-board" class="editor-grid"></div></section>
<section><h2>Resumen ejecutivo</h2><div class="kpis">{kpis}</div></section>
<section class="half"><h2>Publicaciones confirmadas por día (Instagram)</h2>{chart}
<div class="legend na"><span style="background:var(--acc)"></span>Reels<span style="background:#4f6a8f"></span>Imágenes</div></section>
<section class="half"><h2>Alertas</h2><ul>{alert_items}</ul></section>
<section><h2>Entrega por plataforma (confirmado = id o URL de la plataforma)</h2>
<table><tr><th>Plataforma</th><th>Publicado</th><th>Aceptado</th><th>Procesando</th><th>Por verificar</th><th>Rechazado</th><th>Cuota</th></tr>{plat_rows}</table></section>
<section><h2>Proveedores LLM (gratuitos)</h2><table><tr><th>Proveedor</th><th>Éxitos hoy</th><th>Rechazos editoriales</th><th>Latencia</th><th>Disponibilidad reciente</th><th>Circuito</th><th>Último error</th></tr>{llm_rows}</table></section>
<section><h2>Rendimiento editorial</h2>{perf}</section>
<section class="half"><h2>Cola</h2><table>{''.join(f'<tr><td>{e(k)}</td><td>{v}</td></tr>' for k, v in states.most_common())}</table>
<h3>Pendientes más recientes</h3><table><tr><th>Estado</th><th>Titular</th><th>Score</th></tr>{pending_rows}</table></section>
<section class="half"><h2>Motivos de descarte</h2><table><tr><th>Motivo</th><th>Noticias</th></tr>{reason_rows}</table></section>
<section><h2>Últimas publicaciones</h2><table><tr><th>Hora</th><th>Formato</th><th>Titular</th><th>Deporte</th><th>Enlaces</th></tr>{recent_rows}</table></section>
<section><h2>Calendario de partidos importantes</h2><p id="fixture-updated" class="na">Consultando calendario…</p><div id="fixture-list"></div></section></main><script>
(function(){{
const repo='rchiup/futbol-news-bot', api='https://api.github.com/repos/'+repo, board=document.getElementById('editor-board'), info=document.getElementById('editor-refresh'), tabs=document.getElementById('editor-tabs'), feedback=document.getElementById('editor-feedback'), field=document.getElementById('editor-token');
const channels=['youtube','instagram','tiktok','facebook','twitter','threads'], names={{youtube:'YouTube Shorts',instagram:'Instagram',tiktok:'TikTok',facebook:'Facebook',twitter:'X / Twitter',threads:'Threads'}};
let token='', selected='youtube', rows=[], optimistic=new Map(), busy=false, view='pending';
function el(tag,text,parent,cls){{const x=document.createElement(tag);if(text)x.textContent=text;if(cls)x.className=cls;parent.appendChild(x);return x;}}
function headers(t){{return {{Authorization:'Bearer '+t,Accept:'application/vnd.github+json','Content-Type':'application/json'}};}}
function submitted(row,p){{return !['not_attempted','queued','ready'].includes(row.delivery[p] || "not_attempted");}}
const stateNames={{published:'Publicada',accepted:'Aceptada por el proveedor',sending:'En envío',processing:'En procesamiento',verify_pending:'Pendiente de verificación',rejected:'Error de entrega',quota_exhausted:'Cuota agotada'}};
function decisionFor(row,p){{const remote=(row.editor_decisions||{{}})[p], local=optimistic.get(row.id+':'+p);return local&&(!remote||local.issue>remote.issue)?local:remote;}}
function pendingFor(row,p){{return !submitted(row,p)&&!decisionFor(row,p);}}
function visibleFor(row,p){{return view==='pending'?pendingFor(row,p):view==='decided'?Boolean(decisionFor(row,p))&&!submitted(row,p):submitted(row,p);}}
function applyIssues(issues){{for(const item of issues){{if(item.pull_request||item.user?.login?.toLowerCase()!=='rchiup')continue;const match=String(item.title||'').match(/^EDITOR (approve|reject) (instagram|youtube|tiktok|facebook|twitter|threads|all) ([A-Za-z0-9_-]+)$/);if(!match)continue;const [,action,p,id]=match;for(const c of p==='all'?channels:[p]){{const key=id+':'+c,previous=optimistic.get(key);if(!previous||item.number>previous.issue)optimistic.set(key,{{action,issue:item.number}});}}}}}}
async function syncIssues(){{for(let page=1;page<=10;page++){{const response=await fetch(api+'/issues?state=all&creator=rchiup&since='+encodeURIComponent(new Date(Date.now()-3*86400000).toISOString())+'&sort=created&direction=desc&per_page=100&page='+page,{{headers:token?headers(token):{{Accept:'application/vnd.github+json'}},cache:'no-store'}});if(!response.ok)throw Error('Issues HTTP '+response.status);const data=await response.json();applyIssues(data);if(data.length<100)break;}}}}
function plain(s){{return String(s||'').replace(/https?:\\/\\/\\S+/g,'').replace(/\\s+/g,' ').trim();}}
function summary(row){{const text=plain(row.caption||row.description||row.headline||row.title);const pieces=text.match(/[^.!?]+[.!?]+(?:\\s|$)|[^.!?]+$/g)||[text];return pieces.slice(0,2).join(' ').trim().slice(0,280);}}
function scores(row){{const t=plain((row.title||'')+' '+(row.headline||'')).normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase();const hot=/\\b(var|penal\\w*|arbitr\\w*|polem\\w*|controvers\\w*|acus\\w*|escandal\\w*|robo|sancion\\w*|expuls\\w*|despid\\w*|destit\\w*|sacked|referee|critica\\w*|denuncia\\w*)\\b/.test(t);const rivalry=/\\b(clasico|derby|rival\\w*|fichaje|traspaso|transfer|elimin\\w*|descens\\w*|relegat\\w*)\\b/.test(t);const a=Number(row.editor_audience_score??0);return [Math.min(98,Math.max(5,Math.round(15+a*.9+(hot?10:0)+(rivalry?5:0)))),Math.min(98,12+(hot?55:0)+(rivalry?23:0)+(hot&&rivalry?8:0))];}}
function metric(parent,label,n,hot){{const a=el('div','',parent,'news-score');el('span',label,a);el('strong',n+' / 100',a);const track=el('div','',a,'score-track'+(hot?' hot':''));el('i','',track).style.width=n+'%';}}
function button(parent,row,p,action,label){{const b=el('button',label,parent,'editor-btn '+(action==='approve'?'primary':'reject'));b.disabled=!token||busy;b.onclick=()=>decide(row,p,action);}}
async function decide(row,p,action){{if(!token||busy)return;busy=true;draw();feedback.textContent='Guardando decisión…';try{{const r=await fetch(api+'/issues',{{method:'POST',headers:headers(token),body:JSON.stringify({{title:'EDITOR '+action+' '+p+' '+row.id,body:'Decisión desde mesa editorial.'}})}});if(!r.ok)throw Error('HTTP '+r.status);const result=await r.json();if(!result.number)throw Error('Respuesta inválida');for(const c of p==='all'?channels:[p])optimistic.set(row.id+':'+c,{{action,issue:result.number}});feedback.textContent=(action==='approve'?'✓ Aprobada':'✓ Rechazada')+' · '+(p==='all'?'todos los canales':names[p])+' · guardada #'+result.number+'; aplicada en la próxima ejecución.';}}catch(e){{feedback.textContent='No se guardó la decisión: '+e.message;}}finally{{busy=false;draw();}}}}
function draw(){{tabs.replaceChildren();board.replaceChildren();const now=Date.now();for(const p of channels){{const count=rows.filter(r=>pendingFor(r,p)).length;const b=el('button',names[p]+' · '+count,tabs,'editor-btn'+(p===selected?' active':''));b.onclick=()=>{{selected=p;draw();}};}}for(const [v,label] of [['pending','Por decidir'],['decided','Decididas'],['sent','Enviadas / publicadas']]){{const b=el('button',label+' · '+rows.filter(r=>v==='pending'?pendingFor(r,selected):v==='decided'?Boolean(decisionFor(r,selected))&&!submitted(r,selected):submitted(r,selected)).length,tabs,'editor-btn'+(v===view?' active':''));b.onclick=()=>{{view=v;draw();}};}}const pending=rows.filter(r=>visibleFor(r,selected)).sort((a,b)=>scores(b)[0]-scores(a)[0]||Date.parse(b.published_at)-Date.parse(a.published_at));if(!pending.length)el('p','No hay noticias en esta vista.',board,'editor-note');for(const row of pending){{const card=el('article','',board,'news-card');const meta=el('div','',card,'meta');el('span',row.sport||'DEPORTES',meta);el('span',row.source||'',meta);if(row.photo){{const img=el('img','',card);img.alt=row.photo.photographer?'Foto de archivo':'Imagen de archivo';img.loading='lazy';img.referrerPolicy='no-referrer';img.src=row.photo.image_url;const credit=el('a',[row.photo.photographer,row.photo.license].filter(Boolean).join(' · '),card,'news-state');credit.href=row.photo.file_page;credit.rel='noopener noreferrer';credit.target='_blank';}}el('h3',row.headline||row.title||row.id,card,row.photo?'':'graphic-preview');if(/^https?:\\/\\//.test(row.source_url||'')){{const a=el('a','Leer en '+(row.source||'la fuente'),card);a.href=row.source_url;a.rel='noopener noreferrer';a.target='_blank';}}el('small','Hace '+Math.max(0,Math.floor((now-Date.parse(row.published_at))/60000))+' min',meta);el('p',summary(row),card,'summary');if(!submitted(row,selected)&&row.editorial_status==='prioridad_baja'&&!decisionFor(row,selected)){{el('small','Prioridad editorial baja; puedes aprobarla manualmente.',card,'news-state');}}if(row.delivery_error?.[selected]==='cuota_agotada'){{el('small','Cuota de publicación agotada; se respeta el intervalo de reintento.',card,'news-state');}}const m=el('div','',card,'news-scores');const [eng,pol]=scores(row);metric(m,'Potencial engagement',eng,false);metric(m,'Nivel de polémica',pol,true);const decision=decisionFor(row,selected);const ready=Date.parse(row.editor_ready_at), mins=Math.max(0,Math.ceil((ready+3600000-now)/60000));el('div',submitted(row,selected)?(stateNames[row.delivery[selected]]||'Por verificar'):decision?(decision.action==='approve'?'Aprobada · esperando cupo':'Rechazada'):(Number.isFinite(ready)?(mins?'Automático en '+mins+' min si cumple filtros':'Elegible para automático'):'Preparando borrador'),card,'news-state');if(!submitted(row,selected)){{const actions=el('div','',card,'news-actions');button(actions,row,selected,'approve','Aprobar');button(actions,row,selected,'reject','Rechazar');button(actions,row,'all','approve','Todas ✓');button(actions,row,'all','reject','Todas ✕');}}else{{const url=row.links?.[selected];if(url?.startsWith('https://')){{const a=el('a','Ver publicación',card);a.href=url;a.target='_blank';a.rel='noopener noreferrer';}}}}}}}}

const storageKey='chao-editor-token-v1';
function savedToken(){{try{{return localStorage.getItem(storageKey)||'';}}catch(e){{return '';}}}}
function forgetToken(){{try{{localStorage.removeItem(storageKey);}}catch(e){{}}}}
async function connect(t){{if(!t)return;feedback.textContent='Verificando acceso…';try{{const r=await fetch('https://api.github.com/user',{{headers:headers(t)}});if(!r.ok)throw Error('HTTP '+r.status);const user=await r.json();if(user.login.toLowerCase()!=='rchiup')throw Error('Cuenta no autorizada');const q=await fetch(api+'/issues?per_page=1',{{headers:headers(t)}});if(!q.ok)throw Error('Sin acceso a Issues');token=t;await syncIssues();let remembered=true;try{{localStorage.setItem(storageKey,t);}}catch(e){{remembered=false;}}feedback.textContent='Conectado como rchiup · '+(remembered?'acceso recordado en este navegador.':'el navegador no permite recordar el acceso.');}}catch(e){{token='';if(/HTTP (401|403)|Cuenta no autorizada|Sin acceso a Issues/.test(e.message))forgetToken();feedback.textContent='No conectado: '+e.message;}}draw();}}
document.getElementById('editor-connect').onclick=()=>{{const t=field.value.trim();field.value='';return connect(t);}};
document.getElementById('editor-disconnect').onclick=()=>{{token='';forgetToken();field.value='';feedback.textContent='Sesión cerrada; acceso eliminado de este navegador.';draw();}};
async function refresh(){{try{{let r=await fetch('https://raw.githubusercontent.com/'+repo+'/main/data/editor_board.json',{{cache:'no-cache'}});if(!r.ok)r=await fetch('editor_board.json',{{cache:'no-cache'}});if(!r.ok)throw Error('HTTP '+r.status);const data=await r.json();if(!Array.isArray(data))throw Error('Cola inválida');const now=Date.now();rows=data.filter(x=>['draft','awaiting_ai','published','crossposted_only','publish_error'].includes(x.status)&&Date.parse(x.published_at)>now-12*3600000&&Date.parse(x.published_at)<=now&&x.id);draw();await syncIssues();draw();info.textContent='Cola actualizada '+new Date().toLocaleTimeString('es-CL');}}catch(e){{draw();info.textContent='No se pudo sincronizar la cola o las decisiones; se conserva la última lectura.';}}}}
async function refreshFixtures(){{const box=document.getElementById('fixture-list'),stamp=document.getElementById('fixture-updated');try{{const r=await fetch('https://raw.githubusercontent.com/'+repo+'/main/data/match_calendar.json',{{cache:'no-cache'}});if(!r.ok)throw Error('HTTP '+r.status);const data=await r.json();const list=(data.fixtures||[]).filter(x=>Date.parse(x.kickoff)>Date.now()-8*3600000);box.replaceChildren();stamp.textContent='Actualizado '+new Date(data.updated_at).toLocaleString('es-CL',{{timeZone:'America/Santiago'}})+(data.unavailable_leagues?.length?' · algunas competiciones temporalmente no disponibles':'');if(!list.length)box.textContent='Sin partidos disponibles.';for(const x of list.slice(0,100)){{const row=document.createElement('p');const a=x.teams[0],b=x.teams[1];const final=['STATUS_FULL_TIME','STATUS_FINAL','STATUS_FINAL_PEN','STATUS_FINAL_AET'].includes(x.state);row.textContent=new Date(x.kickoff).toLocaleString('es-CL',{{timeZone:'America/Santiago'}})+' · '+x.league+' · '+a.name+' '+(final?a.score+'–'+b.score:'vs.')+' '+b.name+(final?' · Final':'');box.appendChild(row);}}}}catch(e){{stamp.textContent='Calendario temporalmente no disponible; se conserva la última lectura.';}}}}
(async()=>{{const t=savedToken();if(t)await connect(t);await refresh();}})();setInterval(refresh,60000);refreshFixtures();setInterval(refreshFixtures,120000);
}})();
</script></body></html>"""


if __name__ == "__main__":
    if "--queue-only" in sys.argv:
        write_board(ROOT / "data" / "editor_board.json")
        sys.exit(0)
    out = ROOT / "site" / "index.html"
    out.parent.mkdir(exist_ok=True)
    write_board(out.parent / "editor_board.json")
    out.write_text(build(), encoding="utf-8")
    print(f"Dashboard written: {out}")

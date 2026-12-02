"""Static operations + growth dashboard (site/index.html) from committed data.

No secrets are read. Metrics that are not available are shown as "sin datos",
never as zero. Read-only: there are no publishing controls on this page.
"""
from __future__ import annotations

import collections
import html
import json
import statistics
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
        for p in ("tiktok", "youtube"):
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

    perf = ""
    groups = growth.get("groups") or {}
    if growth.get("posts_with_metrics"):
        for dim, label in (("format", "Formato"), ("visual", "Visual"), ("hour_block", "Horario (Chile)"), ("chile", "Ángulo"), ("sport", "Deporte")):
            rows = "".join(f"<tr><td>{e(k)}</td><td>{v['n']}</td><td>{na(v['views_median'])}</td><td>{na(v['reach_median'])}</td>"
                           f"<td>{v['shares_total']}</td><td>{v['saved_total']}</td><td>{v['follows_total']}</td>"
                           f"<td>{'sí' if v['conclusive'] else 'muestra chica'}</td></tr>"
                           for k, v in sorted(groups.get(dim, {}).items()))
            perf += f"<h3>{label}</h3><table><tr><th></th><th>n</th><th>Views med.</th><th>Alcance med.</th><th>Compartidos</th><th>Guardados</th><th>Follows</th><th>Concluyente</th></tr>{rows}</table>"
    else:
        perf = '<p class="na">Todavía no hay métricas por publicación. El recolector toma lecturas a 1, 6, 24 y 72 h; las comparaciones aparecen con al menos 20 posts por grupo.</p>'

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
</style></head><body>
<header><h1>CHAO <b>FELICEVICH</b> · sala de control</h1>
<div class="na">Generado {now.astimezone(TZ).strftime('%d/%m/%Y %H:%M')} (Chile) · última ejecución {e(beat.astimezone(TZ).strftime('%H:%M') if beat else 'sin datos')} · próxima estimada {e(next_run.astimezone(TZ).strftime('%H:%M') if next_run else 'sin datos')}</div></header>
<main>
<section><h2>Mesa editorial · decisiones por canal</h2><p>Aprueba para priorizar, rechaza para bloquear. Sin decisión, las noticias relevantes quedan habilitadas después de 60 minutos desde que están listas. Los límites y controles de calidad siguen vigentes.</p><p class="na" id="editor-refresh">Cargando cola en vivo…</p><div id="editor-board"></div></section>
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
</main><script>
(function(){{
const repo='rchiup/futbol-news-bot', board=document.getElementById('editor-board'), info=document.getElementById('editor-refresh');
const channels=['instagram','youtube','tiktok'];
function element(tag,text,parent){{const x=document.createElement(tag);x.textContent=text;parent.appendChild(x);return x;}}
function submitted(row,p){{return p==='instagram'?Boolean(row.instagram_media_id||row.status==='published'||row.status==='publish_error'):['direct','buffer','zernio'].some(k=>row[k+'_'+p+'_status']);}}
function command(parent,row,p,action,label){{const a=element('a',label,parent);const params=new URLSearchParams({{title:'EDITOR '+action+' '+p+' '+row.id,body:'Decisión editorial para '+p+'. Confirma con Submit new issue.'}});a.href='https://github.com/'+repo+'/issues/new?'+params;a.target='_blank';a.rel='noopener';a.style.cssText='display:inline-block;margin:5px 9px 0 0;padding:5px 9px;border:1px solid currentColor;border-radius:6px;text-decoration:none';if(action==='reject')a.style.color='#ff8282';}}
async function refresh(){{
try{{
const r=await fetch('https://raw.githubusercontent.com/'+repo+'/main/data/queue.json?t='+Date.now(),{{cache:'no-store'}});if(!r.ok)throw Error('HTTP '+r.status);const rows=await r.json();if(!Array.isArray(rows))throw Error('Cola inválida');
const now=Date.now();const candidates=rows.filter(x=>['draft','awaiting_ai','published','crossposted_only'].includes(x.status)&&Date.parse(x.published_at)>now-12*3600000&&Date.parse(x.published_at)<=now&&x.id).sort((a,b)=>(b.editor_audience_score||0)-(a.editor_audience_score||0)||(b.score||0)-(a.score||0));
board.replaceChildren();
for(const p of channels){{const section=element('div','',board);element('h3',p.toUpperCase(),section);const pending=candidates.filter(x=>!submitted(x,p));element('p',pending.length+' noticias disponibles',section);for(const row of pending){{const card=element('div','',section);card.style.cssText='border-bottom:1px solid #1d2a3b;padding:10px 0;';element('strong',row.headline||row.title||row.id,card);const decision=(row.editor_decisions||{{}})[p];const ready=Date.parse(row.editor_ready_at);const mins=Math.max(0,Math.ceil((ready+3600000-now)/60000));let state=decision?decision.action==='approve'?'Aprobada · esperando cupo':'Rechazada':Number.isFinite(ready)?mins?'Automática en '+mins+' min si cumple prioridad':'Elegible para publicación automática':'Preparando borrador';element('div',state+' · score editorial '+(row.editor_audience_score??'—'),card);command(card,row,p,'approve','Aprobar');command(card,row,p,'reject','Rechazar');command(card,row,'all','approve','Aprobar todas');command(card,row,'all','reject','Rechazar todas');}}}}
info.textContent='Actualizado '+new Date().toLocaleTimeString('es-CL')+' · confirma cada decisión en GitHub. Solo se aceptan decisiones de rchiup.';
}}catch(err){{info.textContent='No se pudo actualizar la cola. Reintenta en 60 segundos.';}}
}}
refresh();setInterval(refresh,60000);
}})();
</script></body></html>"""


if __name__ == "__main__":
    out = ROOT / "site" / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(build(), encoding="utf-8")
    print(f"Dashboard written: {out}")
